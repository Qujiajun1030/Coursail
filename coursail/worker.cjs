// stdout is reserved for RPC. Application logs go to the parent's stderr.
const readline = require('node:readline');
const { pathToFileURL } = require('node:url');
const send = process.stdout.write.bind(process.stdout);
process.stdout.write = process.stderr.write.bind(process.stderr);

function decode(value) {
  if (Array.isArray(value)) return value.map(decode);
  if (!value || typeof value !== 'object') return value;
  if (value.$coursail === 'bytes') return Buffer.from(value.value, 'base64');
  const pairs = value.$coursail === 'object' ? value.value : Object.entries(value);
  return Object.fromEntries(pairs.map(([k, v]) => [k, decode(v)]));
}

function encode(value) {
  if (value instanceof Uint8Array) {
    return { $coursail: 'bytes', value: Buffer.from(value).toString('base64') };
  }
  if (Array.isArray(value)) return value.map(encode);
  if (value && typeof value === 'object') {
    const proto = Object.getPrototypeOf(value);
    if (proto !== null && proto !== Object.prototype) {
      throw new TypeError('Convert non-plain objects to JSON data before returning');
    }
    const pairs = Object.entries(value).map(([k, v]) => [k, encode(v)]);
    if (Object.hasOwn(value, '$coursail')) return { $coursail: 'object', value: pairs };
    return Object.fromEntries(pairs);
  }
  if (value === null || typeof value === 'boolean' || typeof value === 'string') return value;
  if (Number.isFinite(value) && (!Number.isInteger(value) || Number.isSafeInteger(value))) return value;
  throw new TypeError('Expected JSON data or Uint8Array; encode large integers as strings');
}

async function invoke({ id, path, name, rows }) {
  let index = null;
  try {
    // Node caches the module by URL, including concurrent first imports.
    const mod = await import(pathToFileURL(path).href);
    const own = (obj, key) => obj != null && Object.hasOwn(obj, key);
    const target = own(mod.default, name) ? mod.default : mod;
    if (!own(target, name) || typeof target[name] !== 'function') {
      throw new TypeError(`Missing exported function: ${name}`);
    }
    const result = [];
    for (const [i, row] of rows.entries()) {
      index = i;
      result.push(encode(await target[name](...decode(row))));
    }
    send(JSON.stringify({ id, result }) + '\n');
  } catch (err) {
    const error = { name: String(err?.name ?? 'Error'), message: String(err?.message ?? err),
                    stack: String(err?.stack ?? ''), index };
    send(JSON.stringify({ id, error }) + '\n');
  }
}

readline.createInterface({ input: process.stdin, crlfDelay: Infinity })
  .on('line', line => invoke(JSON.parse(line)))
  .on('close', () => process.exit(0));
