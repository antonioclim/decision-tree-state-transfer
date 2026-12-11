import { readFile } from 'node:fs/promises';
import assert from 'node:assert/strict';
import { certifyBudgetPair } from './certificate.mjs';

async function exampleFile(name) {
  return JSON.parse(await readFile(new URL(`examples/${name}.json`, import.meta.url), 'utf8'));
}

const result = certifyBudgetPair(await exampleFile('minimal'));
assert.deepEqual(result, await exampleFile('expected'));
console.log(JSON.stringify(result, null, 2));
