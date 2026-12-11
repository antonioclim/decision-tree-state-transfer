import assert from 'node:assert/strict';
import { certifyOrdinalRadius } from './ordinal_radius.mjs';

const leaf = (action) => ({ type: 'leaf', action });
const member = (fitness, action) => ({ fitness, tree: leaf(action) });
const split = { type: 'split', feature: 0, threshold_bits: '0000000000000000', left: leaf(0), right: leaf(1) };

function inversions(order) {
  let distance = 0;
  for (const [i, earlier] of order.entries()) {
    for (const later of order.slice(i + 1)) distance += Number(earlier > later);
  }
  return distance;
}

function verifyWitness(report, input) {
  const { predictorWitness: witness } = report;
  assert(witness !== null);
  assert.equal(inversions(witness.order), witness.ordinalDistance);
  assert.equal(witness.order.reduce((winner, i) => witness.endpointScores[i] > witness.endpointScores[winner] ? i : winner), witness.target);
  assert.equal(witness.input.length, input.dimensions);
  assert(witness.input.every(Number.isFinite));
  assert.notEqual(witness.baselineAction, witness.targetAction);
}

const fixed = {
  population: [member(2, 0), member(1, 1), member(2, 0), { fitness: 2, tree: split }],
  incumbent: leaf(0), prefixWork: 10, dimensions: 1,
};
const certificate = certifyOrdinalRadius(fixed);
assert.equal(certificate.threshold, 13);
assert.deepEqual(certificate.winnerCostsAtOrAboveThreshold, [0, null, 2, 3]);
assert.equal(certificate.minimumWinnerIdentityChangeAtOrAboveThreshold, 2);
assert.equal(certificate.minimumPredictorChangeAtOrAboveThreshold, 3);
assert.equal(certificate.minimumPredictorChangeBelowThreshold, null);
verifyWitness(certificate, fixed);

const boxed = { ...fixed, scoreIntervals: [[1, 2], [1, 1], [1, 2], [1, 3]] };
const intervalCertificate = certifyOrdinalRadius(boxed);
assert.deepEqual(intervalCertificate.winnerCostsAtOrAboveThreshold, [0, 1, 0, 0]);
assert.equal(intervalCertificate.minimumPredictorChangeAtOrAboveThreshold, 0);
verifyWitness(intervalCertificate, boxed);

const backward = {
  ...fixed, population: [member(0, 1), member(1, 1), member(2, 0)],
  scoreIntervals: [[0, 2], [1, 2], [2, 2]],
};
const backwardCertificate = certifyOrdinalRadius(backward);
assert.deepEqual(backwardCertificate.winnerCostsAtOrAboveThreshold, [0, 0, 0]);
assert.equal(backwardCertificate.predictorWitness.target, 0);
verifyWitness(backwardCertificate, backward);

const single = certifyOrdinalRadius({ ...fixed, population: [member(-0, 0)], scoreIntervals: [[-Number.MIN_VALUE, 0]] });
assert.deepEqual(single.winnerCostsAtOrAboveThreshold, [0]);
assert.equal(single.minimumPredictorChangeAtOrAboveThreshold, null);

assert.throws(() => certifyOrdinalRadius({ ...boxed, scoreIntervals: [[0, 1]] }), /one score interval/);
assert.throws(() => certifyOrdinalRadius({ ...boxed, scoreIntervals: [[0, 1], [1, 1], [1, 2], [1, 3]] }), /nominal score/);
assert.throws(() => certifyOrdinalRadius({ ...fixed, population: [member(Infinity, 0)] }), /finite nominal scores/);
assert.throws(() => certifyOrdinalRadius({ ...fixed, prefixWork: Number.MAX_SAFE_INTEGER }), /threshold/);
console.log(JSON.stringify({ result: 'PASS', fixedRadius: 3, scoreIntervalRadius: 0, singletonRadius: null }));
