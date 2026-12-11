import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { treeWitness } from './certificate.mjs';

/**
 * Exact selection-layer sensitivity for a complete, stable maximiser scan.
 * Population order is the increasing nominal ordinal order, including all
 * candidates. A null distance means unreachable, rather than a distance of 0.
 */
export function certifyOrdinalRadius({ population, scoreIntervals, incumbent, prefixWork, dimensions }) {
  if (!Array.isArray(population) || population.length === 0 || !Number.isSafeInteger(prefixWork) || prefixWork < 0) {
    throw new TypeError('Expected a nonempty population and nonnegative safe-integer prefix work');
  }
  const threshold = prefixWork + (population.length - 1);
  if (!Number.isSafeInteger(threshold)) throw new RangeError('Scan threshold exceeds the safe-integer range');
  treeWitness(incumbent, incumbent, dimensions);
  const scores = population.map((member) => member.fitness);
  if (!scores.every(Number.isFinite)) throw new TypeError('Expected finite nominal scores');
  const bounds = scoreIntervals === undefined ? scores.map((score) => [score, score]) : scoreIntervals;
  if (!Array.isArray(bounds) || bounds.length !== scores.length) throw new TypeError('Expected one score interval per member');

  let baseline = 0;
  let floor = -Infinity;
  let firstFloor = 0;
  for (const [index, pair] of bounds.entries()) {
    if (!Array.isArray(pair) || pair.length !== 2 || !pair.every(Number.isFinite) ||
        pair[0] > scores[index] || pair[1] < scores[index]) {
      throw new TypeError('Expected a finite closed interval containing the nominal score');
    }
    if (scores[index] > scores[baseline]) baseline = index;
    if (pair[0] > floor) {
      floor = pair[0];
      firstFloor = index;
    }
  }

  const winnerCosts = bounds.map(([, upper], target) => {
    if (upper < floor) return null;
    if (upper > floor) return 0;
    return Math.max(0, target - firstFloor);
  });
  const baselineTree = population[baseline].tree;
  treeWitness(baselineTree, baselineTree, dimensions);
  let firstIdentityChange = Infinity;
  let bestChange = null;
  for (const [target, distance] of winnerCosts.entries()) {
    if (target === baseline || distance === null) continue;
    firstIdentityChange = Math.min(firstIdentityChange, distance);
    if (bestChange !== null && distance >= bestChange.distance) continue;
    const difference = treeWitness(baselineTree, population[target].tree, dimensions);
    if (difference) bestChange = { target, distance, difference };
  }

  let predictorWitness = null;
  if (bestChange !== null) {
    const { target, distance, difference } = bestChange;
    const order = scores.map((_, i) => i);
    order.splice(target, 1);
    order.splice(target - distance, 0, target);
    predictorWitness = {
      target,
      ordinalDistance: distance,
      order,
      endpointScores: bounds.map(([lower, upper], i) => i === target ? upper : lower),
      input: difference.x,
      baselineAction: difference.leftAction,
      targetAction: difference.rightAction,
    };
  }

  return {
    threshold,
    baselineWinner: baseline,
    scoreFloor: floor,
    firstScoreFloorIndex: firstFloor,
    winnerCostsAtOrAboveThreshold: winnerCosts,
    minimumWinnerIdentityChangeAtOrAboveThreshold: Number.isFinite(firstIdentityChange) ? firstIdentityChange : null,
    minimumPredictorChangeBelowThreshold: null,
    minimumPredictorChangeAtOrAboveThreshold: predictorWitness?.ordinalDistance ?? null,
    predictorWitness,
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [, , inputPath, ...extra] = process.argv;
  if (!inputPath || extra.length > 0) {
    console.error('Usage: node ordinal_radius.mjs <input.json>');
    process.exitCode = 2;
  } else {
    try {
      const input = JSON.parse(readFileSync(inputPath === '-' ? 0 : inputPath, 'utf8'));
      console.log(JSON.stringify(certifyOrdinalRadius(input), null, 2));
    } catch (error) {
      console.error(error.message);
      process.exitCode = 1;
    }
  }
}
