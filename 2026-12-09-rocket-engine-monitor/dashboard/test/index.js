// Entry point so that `node --test dashboard/test/` works: Node 22 runs a
// directory argument as a module, which resolves to this file. It loads every
// *.test.mjs file in this folder; each registers its tests with node:test.
// `node --test dashboard/test/*.test.mjs` runs the same files directly.
import { readdirSync } from 'node:fs';

const here = new URL('./', import.meta.url);
const files = readdirSync(here).filter((f) => f.endsWith('.test.mjs')).sort();
for (const f of files) await import(new URL(f, here));
