// SPDX-License-Identifier: MIT
// Node 24. Keep the published JavaScript importable without a compiler.
import { readFileSync, writeFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';

const source = readFileSync(new URL('../decide.mts', import.meta.url), 'utf8');
const generated = stripTypeScriptTypes(source, { mode: 'transform' });
const target = new URL('../decide.mjs', import.meta.url);
if (process.argv.includes('--check')) {
  if (generated !== readFileSync(target, 'utf8')) {
    console.error('Run node scripts/generate.mjs with Node 24 and check the diff.');
    process.exitCode = 1;
  }
} else {
  writeFileSync(target, generated);
}
