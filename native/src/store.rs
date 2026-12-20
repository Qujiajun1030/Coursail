//! Transactional queue and record writes. Schema ownership and recovery stay in the SDK.
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use rusqlite::{params, Connection, OpenFlags, OptionalExtension, TransactionBehavior};
use serde_json::Value;
use std::sync::Mutex;
use std::time::Duration;

type Claim = (i64, String, String, i64);
type Counts = (u64, u64, u64);
type Buffer = Vec<(String, Vec<Value>)>;

#[derive(Debug)]
enum Error {
    Invalid(String),
    Sql(rusqlite::Error),
    Closed,
    Poisoned,
}

impl From<rusqlite::Error> for Error {
    fn from(err: rusqlite::Error) -> Self {
        Self::Sql(err)
    }
}

impl From<Error> for PyErr {
    fn from(err: Error) -> Self {
        match err {
            Error::Invalid(message) => PyValueError::new_err(message),
            Error::Sql(e) => PyRuntimeError::new_err(format!("SQLite: {e}")),
            Error::Closed => PyRuntimeError::new_err("Store is closed"),
            Error::Poisoned => PyRuntimeError::new_err("Store connection lock poisoned"),
        }
    }
}

fn claim_rows(db: &mut Connection, batch: &str, limit: usize) -> Result<Vec<Claim>, Error> {
    if limit == 0 {
        return Ok(Vec::new());
    }
    let limit = i64::try_from(limit).map_err(|_| Error::Invalid("limit too large".into()))?;
    // Acquire the write lock before observing ready work. UPDATE RETURNING does not
    // guarantee order, so preserve the order of the indexed SELECT explicitly.
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let selected = {
        let mut stmt = tx.prepare_cached(
            "SELECT id,handler,payload,attempts FROM work WHERE batch=? AND status='pending'
             ORDER BY priority DESC,id LIMIT ?",
        )?;
        let rows = stmt.query_map(params![batch, limit], |row| {
            Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?))
        })?;
        rows.collect::<rusqlite::Result<Vec<Claim>>>()?
    };
    {
        let mut mark =
            tx.prepare_cached("UPDATE work SET status='running' WHERE id=? AND status='pending'")?;
        for (id, ..) in &selected {
            if mark.execute([id])? != 1 {
                return Err(Error::Invalid(format!("Cannot claim work {id}")));
            }
        }
    }
    tx.commit()?;
    Ok(selected)
}

fn write_buffer(
    db: &mut Connection,
    work_id: Option<i64>,
    batch: &str,
    buffer_json: &str,
) -> Result<Counts, Error> {
    write_group(
        db,
        &work_id.into_iter().collect::<Vec<_>>(),
        batch,
        buffer_json,
    )
}

fn write_group(
    db: &mut Connection,
    work_ids: &[i64],
    batch: &str,
    buffer_json: &str,
) -> Result<Counts, Error> {
    let entries: Buffer = serde_json::from_str(buffer_json)
        .map_err(|e| Error::Invalid(format!("Malformed work buffer: {e}")))?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let (mut inserted, mut updated, mut unchanged) = (0, 0, 0);
    for (index, (kind, values)) in entries.iter().enumerate() {
        // Keys, payloads and records are already canonical strings from the SDK.
        // Re-encoding them here could change the representation of numeric keys.
        use Value::{Number as N, String as S};
        match (kind.as_str(), values.as_slice()) {
            ("cursor", [S(name), S(value)]) => {
                tx.prepare_cached(
                    "INSERT INTO checkpoints(name,value) VALUES(?,?)
                     ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                )?
                .execute(params![name, value])?;
            }
            ("work", [S(owner), S(handler), S(key), S(payload), N(priority)]) if owner == batch => {
                let priority = priority.as_i64().ok_or_else(|| {
                    Error::Invalid(format!("Expected integer priority at buffer index {index}"))
                })?;
                tx.prepare_cached(
                    "INSERT INTO work(batch,handler,k,payload,priority) VALUES(?,?,?,?,?)
                     ON CONFLICT(batch,handler,k) DO NOTHING",
                )?
                .execute(params![batch, handler, key, payload, priority])?;
            }
            ("invalid", [S(dataset), S(error), S(body)]) => {
                tx.prepare_cached("INSERT INTO rejects(batch,dataset,error,body) VALUES(?,?,?,?)")?
                    .execute(params![batch, dataset, error, body])?;
            }
            ("data", [S(dataset), S(key), S(body)]) => {
                let previous: Option<String> = tx
                    .prepare_cached("SELECT body FROM records WHERE dataset=? AND k=?")?
                    .query_row(params![dataset, key], |row| row.get(0))
                    .optional()?;
                match previous {
                    Some(old) if old == *body => {
                        unchanged += 1;
                        continue;
                    }
                    Some(_) => updated += 1,
                    None => inserted += 1,
                }
                tx.prepare_cached(
                    "INSERT INTO records(dataset,k,body) VALUES(?,?,?)
                     ON CONFLICT(dataset,k) DO UPDATE SET body=excluded.body",
                )?
                .execute(params![dataset, key, body])?;
                tx.prepare_cached(
                    "INSERT INTO changes(run,dataset,k,body) VALUES(?,?,?,?)
                     ON CONFLICT(run,dataset,k) DO UPDATE SET body=excluded.body",
                )?
                .execute(params![batch, dataset, key, body])?;
            }
            _ => {
                return Err(Error::Invalid(format!(
                    "Invalid work buffer entry at index {index}"
                )))
            }
        }
    }
    for id in work_ids {
        let changed = tx.prepare_cached(
            "UPDATE work SET status='done',diagnostic=NULL WHERE id=? AND batch=? AND status='running'"
        )?.execute(params![id,batch])?;
        if changed != 1 {
            return Err(Error::Invalid(format!(
                "Work {id} is not running in this batch"
            )));
        }
    }
    tx.commit()?;
    Ok((inserted, updated, unchanged))
}

fn finish_row(db: &Connection, id: i64, status: &str, diagnostic: &str) -> Result<(), Error> {
    if !matches!(status, "pending" | "failed" | "skipped") {
        return Err(Error::Invalid("Expected pending, failed or skipped".into()));
    }
    // SQLite atomically commits the single UPDATE, including the attempt count.
    let changed = db.prepare_cached(
        "UPDATE work SET status=?,attempts=attempts+1,diagnostic=? WHERE id=? AND status='running'",
    )?.execute(params![status, diagnostic, id])?;
    if changed != 1 {
        return Err(Error::Invalid(format!("Work {id} is not running")));
    }
    Ok(())
}

#[pyclass(frozen, module = "coursail._native")]
pub struct Store {
    connection: Mutex<Option<Connection>>,
}

impl Store {
    fn with_db<T>(
        &self,
        operation: impl FnOnce(&mut Connection) -> Result<T, Error>,
    ) -> Result<T, Error> {
        let mut lock = self.connection.lock().map_err(|_| Error::Poisoned)?;
        operation(lock.as_mut().ok_or(Error::Closed)?)
    }

    fn release(&self) -> Result<(), Error> {
        let mut lock = self.connection.lock().map_err(|_| Error::Poisoned)?;
        if let Some(db) = lock.take() {
            if let Err((db, err)) = db.close() {
                *lock = Some(db);
                return Err(err.into());
            }
        }
        Ok(())
    }
}

#[pymethods]
impl Store {
    #[new]
    fn new(py: Python<'_>, path: &str) -> PyResult<Self> {
        let db = py
            .detach(|| -> rusqlite::Result<Connection> {
                let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_WRITE)?;
                db.busy_timeout(Duration::from_secs(5))?;
                db.execute_batch("PRAGMA synchronous=FULL;")?;
                Ok(db)
            })
            .map_err(Error::Sql)?;
        Ok(Self {
            connection: Mutex::new(Some(db)),
        })
    }

    fn claim(&self, py: Python<'_>, batch: &str, limit: usize) -> PyResult<Vec<Claim>> {
        Ok(py.detach(|| self.with_db(|db| claim_rows(db, batch, limit)))?)
    }

    #[pyo3(signature = (work_id, batch, buffer_json))]
    fn commit(
        &self,
        py: Python<'_>,
        work_id: Option<i64>,
        batch: &str,
        buffer_json: &str,
    ) -> PyResult<Counts> {
        Ok(py.detach(|| self.with_db(|db| write_buffer(db, work_id, batch, buffer_json)))?)
    }

    fn finish(&self, py: Python<'_>, id: i64, status: &str, diagnostic_json: &str) -> PyResult<()> {
        Ok(py.detach(|| self.with_db(|db| finish_row(db, id, status, diagnostic_json)))?)
    }

    fn commit_group(
        &self,
        py: Python<'_>,
        ids: Vec<i64>,
        batch: &str,
        actions: &str,
    ) -> PyResult<Counts> {
        Ok(py.detach(|| self.with_db(|db| write_group(db, &ids, batch, actions)))?)
    }

    fn close(&self, py: Python<'_>) -> PyResult<()> {
        Ok(py.detach(|| self.release())?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> Connection {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch(
            "CREATE TABLE work(id INTEGER PRIMARY KEY,batch TEXT,handler TEXT,k TEXT,payload TEXT,
              priority INTEGER,status TEXT DEFAULT 'pending',attempts INTEGER DEFAULT 0,diagnostic TEXT,
              UNIQUE(batch,handler,k));
             CREATE TABLE records(dataset TEXT,k TEXT,body TEXT,PRIMARY KEY(dataset,k));
             CREATE TABLE changes(run TEXT,dataset TEXT,k TEXT,body TEXT,PRIMARY KEY(run,dataset,k));
             CREATE TABLE checkpoints(name TEXT PRIMARY KEY,value TEXT);
             CREATE TABLE rejects(batch TEXT,dataset TEXT,error TEXT,body TEXT);",
        ).unwrap();
        db
    }

    fn seed(db: &mut Connection) {
        write_buffer(
            db,
            None,
            "a",
            r#"[
            ["work",["a","page","1","1",0]],
            ["work",["a","page","2","2",3]],
            ["work",["a","page","3","3",3]],
            ["work",["a","page","2","2",7]]
        ]"#,
        )
        .unwrap();
    }

    #[test]
    fn claims_in_priority_order_and_retries_once() {
        let mut db = fixture();
        seed(&mut db);
        assert!(claim_rows(&mut db, "b", 5).unwrap().is_empty());
        assert!(claim_rows(&mut db, "a", 0).unwrap().is_empty());
        let claimed = claim_rows(&mut db, "a", 2).unwrap();
        assert_eq!(claimed.iter().map(|r| r.0).collect::<Vec<_>>(), [2, 3]);
        assert_eq!(claim_rows(&mut db, "a", 5).unwrap().len(), 1);
        finish_row(&db, 2, "pending", "{}").unwrap();
        assert!(finish_row(&db, 2, "failed", "{}").is_err());
        let retry = claim_rows(&mut db, "a", 3).unwrap();
        assert_eq!(retry, [(2, "page".into(), "2".into(), 1)]);
        write_buffer(&mut db, Some(2), "a", "[]").unwrap();
        let done: bool = db
            .query_row(
                "SELECT status='done' AND diagnostic IS NULL FROM work WHERE id=2",
                [],
                |r| r.get(0),
            )
            .unwrap();
        assert!(done);
    }

    #[test]
    fn commit_counts_writes_and_keeps_last_change() {
        let mut db = fixture();
        let actions = r#"[
            ["data",["茶","1","11"]], ["data",["茶","1","11"]], ["data",["茶","1","12"]],
            ["cursor",["offset","12"]], ["invalid",["茶","{}","null"]]
        ]"#;
        assert_eq!(
            write_buffer(&mut db, None, "a", actions).unwrap(),
            (1, 1, 1)
        );
        let summary: (String, String, i64) = db.query_row(
            "SELECT body, (SELECT value FROM checkpoints), (SELECT count(*) FROM rejects) FROM changes WHERE run='a'",
            [], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        ).unwrap();
        assert_eq!(summary, ("12".into(), "12".into(), 1));
    }

    #[test]
    fn stale_member_rolls_back_group() {
        let mut db = fixture();
        seed(&mut db);
        claim_rows(&mut db, "a", 2).unwrap();
        assert!(write_group(&mut db, &[2, 1], "a", r#"[["data",["items","1","{}"]]]"#).is_err());
        assert_eq!(
            db.query_row("SELECT count(*) FROM records", [], |r| r.get::<_, u32>(0))
                .unwrap(),
            0
        );
        write_group(&mut db, &[2, 3], "a", "[]").unwrap();
    }

    #[test]
    fn stale_or_malformed_write_rolls_back_everything() {
        let mut db = fixture();
        seed(&mut db);
        claim_rows(&mut db, "a", 1).unwrap();
        let actions = r#"[["cursor",["x","1"]],["data",["d","1","{}"]],
            ["invalid",["d","{}","null"]],["work",["a","child","1","1",0]]]"#;
        assert!(write_buffer(&mut db, Some(1), "a", actions).is_err());
        assert!(write_buffer(
            &mut db,
            Some(2),
            "a",
            r#"[["cursor",["x","2"]],["oops",[]]]"#
        )
        .is_err());
        let count: i64 = db
            .query_row(
                "SELECT (SELECT COUNT(*) FROM checkpoints)+(SELECT COUNT(*) FROM changes)+
             (SELECT COUNT(*) FROM records)+(SELECT COUNT(*) FROM rejects)+
             (SELECT COUNT(*) FROM work WHERE handler='child')",
                [],
                |r| r.get(0),
            )
            .unwrap();
        assert_eq!(count, 0);
    }

    #[test]
    fn closing_twice_is_safe_and_further_access_fails() {
        let store = Store {
            connection: Mutex::new(Some(fixture())),
        };
        store.release().unwrap();
        store.release().unwrap();
        assert!(matches!(store.with_db(|_| Ok(())), Err(Error::Closed)));
    }
}
