import assert from 'node:assert/strict';
import {
  certifyBudgetPair, certifyOrdinalEnvelope, compactOrdinals, treeWitness,
} from './certificate.mjs';

const leaf = (action) => ({ type: 'leaf', action });
function split(feature, threshold, left, right) {
  const bits = Buffer.alloc(8);
  bits.writeDoubleBE(threshold);
  return {
    type: 'split', feature, threshold_bits: bits.toString('hex'),
    left: structuredClone(left), right: structuredClone(right),
  };
}

function evaluate(node, x) {
  if (node.type === 'leaf') return node.action;
  const threshold = Buffer.from(node.threshold_bits, 'hex').readDoubleBE();
  return evaluate(x[node.feature] < threshold ? node.left : node.right, x);
}

const left = leaf(0);
const right = leaf(1);
const trees = [left, right];
const cuts = [-Number.MAX_VALUE, -1, -0, 0, Number.MIN_VALUE, 1, Number.MAX_VALUE];
for (const threshold of cuts) {
  for (const feature of [0, 1]) {
    trees.push(split(feature, threshold, left, right), split(feature, threshold, right, left));
  }
}
trees.push(
  split(0, -1, split(0, 1, left, right), left),
  split(0, 1, split(0, -1, left, right), right),
  split(1, 0, split(0, 0, right, left), split(0, 0, left, right)),
);
const representatives = [-Number.MAX_VALUE, ...cuts];
let pairsChecked = 0;
for (let i = 0; i < trees.length; i++) {
  for (let j = i; j < trees.length; j++) {
    const witness = treeWitness(trees[i], trees[j], 2);
    const differs = representatives.some((x1) => representatives.some(
      (x2) => evaluate(trees[i], [x1, x2]) !== evaluate(trees[j], [x1, x2]),
    ));
    assert.equal(witness !== null, differs);
    if (witness) {
      assert(witness.x.every(Number.isFinite));
      assert.equal(evaluate(trees[i], witness.x), witness.leftAction);
      assert.equal(evaluate(trees[j], witness.x), witness.rightAction);
      assert.notEqual(witness.leftAction, witness.rightAction);
    }
    pairsChecked++;
  }
}

const flat = (work, incumbent, installed) => ({ work, incumbent, installed });
let budgetCases = 0;
for (const a of [0, 1, 3]) {
  for (const b of [0, 1, 3]) {
    for (const h1 of [left, right]) {
      for (const h2 of [left, right]) {
        for (const g1 of [left, right]) {
          for (const g2 of [left, right]) {
            const certificate = certifyBudgetPair({
              left: flat(a, h1, g1), right: flat(b, h2, g2), dimensions: 1,
            });
            const caps = [0, 1, 2, 3, 4];
            const commitCap = caps.find((cap) => (cap >= a) !== (cap >= b));
            const predictCap = caps.find((cap) => (cap >= a ? g1 : h1).action !== (cap >= b ? g2 : h2).action);
            assert.equal(certificate.commitWitnessBudget, commitCap ?? null);
            assert.equal(certificate.predictionWitnessBudget, predictCap ?? null);
            budgetCases++;
          }
        }
      }
    }
  }
}

const endpointTrap = certifyBudgetPair({
  left: flat(100, left, right), right: flat(101, left, right), dimensions: 1,
});
assert.equal(endpointTrap.predictionWitnessBudget, 100);
assert.deepEqual(endpointTrap.intervals.map((entry) => entry.predictionWitness !== null), [false, true, false]);

const population = [
  { tree: left, fitness: 0.5 }, { tree: right, fitness: 0.5 },
  { tree: split(0, 1, left, left), fitness: 0.5 }, { tree: right, fitness: 0 },
];
const envelope = certifyOrdinalEnvelope({ population, incumbent: left, prefixWork: 9, dimensions: 1 });
assert.equal(envelope.threshold, 12);
assert.deepEqual(envelope.functionalClassesAtOrAboveThreshold, [[0, 2], [1]]);
assert.equal(envelope.ordinalOrderInsensitive, false);
assert.deepEqual(envelope.predictionWitness, { x: [0], leftAction: 0, rightAction: 1, memberIndices: [0, 1] });

const snapshot = {
  schema_version: 2, key: '0000000000000000', config: { populationSize: 2 }, nextOrdinal: 12,
  completedUpdates: 3, scoredThrough: 10, failed: false, treatmentApplied: false, eventSerial: 5,
  championOrdinal: 11,
  population: [{ ordinal: 11, id: 'b', tree: right, parents: [] }, { ordinal: 2, id: 'a', tree: left, parents: [] }],
};
const compact = compactOrdinals(snapshot);
assert.equal(compact.championOrdinal, 1);
assert.equal(compact.nextOrdinal, 2);
assert.deepEqual(compact.population.map((member) => [member.ordinal, member.id]), [[1, 'b'], [0, 'a']]);
assert.equal(snapshot.nextOrdinal, 12);

assert.throws(() => treeWitness(split(0, Infinity, left, right), left, 1), /finite/);
assert.throws(() => treeWitness(split(1, 0, left, right), left, 1), /feature/);
assert.throws(() => certifyOrdinalEnvelope({ population, incumbent: left, prefixWork: Number.MAX_SAFE_INTEGER, dimensions: 1 }), /safe integer/);
assert.throws(() => compactOrdinals({ ...snapshot, championOrdinal: 99 }), /Champion ordinal/);
assert.throws(() => compactOrdinals({ ...snapshot, nextOrdinal: 11 }), /allocator/);
assert.throws(() => certifyBudgetPair({ left: flat(-1, left, right), right: flat(1, left, right), dimensions: 1 }), /safe integer/);

console.log(JSON.stringify({ verdict: 'PASS', binary64TreePairs: pairsChecked, budgetPairs: budgetCases, analyticalBoundaryCases: 6 }, null, 2));
