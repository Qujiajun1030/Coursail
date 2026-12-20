const fs = require('node:fs');
const {pathToFileURL} = require('node:url');
console.log = console.error;
(async () => {
  const [, , path, name] = process.argv;
  const mod = await import(pathToFileURL(path).href);
  const fn = mod[name] ?? mod.default?.[name];
  if (typeof fn !== 'function') throw new Error(`Missing function: ${name}`);
  const args = JSON.parse(fs.readFileSync(0, 'utf8'));
  fs.writeFileSync(1, JSON.stringify(await fn(...args)));
})().catch(err => { console.error(err); process.exitCode = 1; });
