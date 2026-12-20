//! Allocation-free execution controller. One instance per Run, driven by the SDK coordinator.
#![cfg_attr(windows, no_std)]

#[cfg(windows)]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! { loop { core::hint::spin_loop() } }

#[repr(C)]
#[derive(Default)]
pub struct Run {
    limit: u64, retries: u64, running: u64, succeeded: u64,
    skipped: u64, failed: u64, retried: u64, peak: u64,
    inserted: u64, updated: u64, unchanged: u64,
}

// Events: 0 capacity, 1 dispatch, 2 success, 3 skip, 4 failure,
// 5..7 committed data, 8 settle. Only the coordinator mutates this state.
#[no_mangle]
pub extern "C" fn flux_step(run: &mut Run, event: u32, arg: u64) -> i64 {
    match event {
        0 => run.limit.saturating_sub(run.running) as i64,
        1 if run.running < run.limit => {
            run.running += 1;
            run.peak = run.peak.max(run.running);
            1
        }
        2..=4 if run.running > 0 => {
            run.running -= 1;
            match event {
                2 => run.succeeded += 1,
                3 => run.skipped += 1,
                _ if arg <= run.retries => { run.retried += 1; return 1; }
                _ => run.failed += 1,
            }
            0
        }
        5 => { run.inserted += arg; 0 }
        6 => { run.updated += arg; 0 }
        7 => { run.unchanged += arg; 0 }
        8 if arg != 0 || run.running != 0 => 2,
        8 if run.failed == 0 => 0,
        8 if run.succeeded > 0 || run.inserted + run.updated > 0 => 1,
        8 => 2,
        _ => -1,
    }
}
