import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const MIN_FINITE = -Number.MAX_VALUE;

function requireCount(value, name) {
  if (!Number.isSafeInteger(value) || value < 0) {
    throw new TypeError(`${name} must be a non-negative safe integer`);
  }
}

function thresholdFromBits(bits) {
  if (typeof bits !== 'string' || !/^[0-9a-f]{16}$/i.test(bits)) {
    throw new TypeError('Expected a 16-digit binary64 threshold');
  }
  const threshold = Buffer.from(bits, 'hex').readDoubleBE();
  if (!Number.isFinite(threshold)) throw new TypeError('Threshold must be finite');
  return threshold;
}

function partition(tree, dimensions) {
  requireCount(dimensions, 'Dimension');
  if (dimensions === 0) throw new RangeError('Dimension must be positive');

  const pending = [{
    tree, lower: Array(dimensions).fill(MIN_FINITE), upper: Array(dimensions).fill(Infinity),
  }];
  const boxes = [];
  const seen = new WeakSet();
  while (pending.length > 0) {
    const { tree: node, lower, upper } = pending.pop();
    if (node === null || typeof node !== 'object' || seen.has(node)) {
      throw new TypeError('Expected separate, acyclic tree nodes');
    }
    seen.add(node);
    if (node.type === 'leaf') {
      if (node.action !== 0 && node.action !== 1) throw new TypeError('Expected a binary leaf action');
      if (lower.every((lo, coordinate) => lo < upper[coordinate])) {
        boxes.push({ lower, upper, action: node.action });
      }
      continue;
    }
    if (node.type !== 'split' || !Number.isInteger(node.feature) ||
        node.feature < 0 || node.feature >= dimensions) {
      throw new TypeError('Invalid split node or feature');
    }

    const threshold = thresholdFromBits(node.threshold_bits);
    const leftUpper = upper.slice();
    const rightLower = lower.slice();
    leftUpper[node.feature] = Math.min(upper[node.feature], threshold);
    rightLower[node.feature] = Math.max(lower[node.feature], threshold);
    pending.push(
      { tree: node.right, lower: rightLower, upper },
      { tree: node.left, lower, upper: leftUpper },
    );
  }
  return boxes;
}

function boxWitness(left, right) {
  for (const a of left) {
    for (const b of right) {
      if (a.action === b.action) continue;
      const x = [];
      for (let coordinate = 0; coordinate < a.lower.length; coordinate++) {
        const lo = Math.max(a.lower[coordinate], b.lower[coordinate]);
        const hi = Math.min(a.upper[coordinate], b.upper[coordinate]);
        if (lo >= hi) break;
        x.push(lo <= 0 && 0 < hi ? 0 : lo);
      }
      if (x.length === a.lower.length) {
        return { x, leftAction: a.action, rightAction: b.action };
      }
    }
  }
  return null;
}

/** Exact disagreement on finite binary64 inputs under the SDK's strict-less-than rule. */
export function treeWitness(leftTree, rightTree, dimensions) {
  return boxWitness(partition(leftTree, dimensions), partition(rightTree, dimensions));
}

/**
 * Compare two observed warm-state mandatory traces. The caller must establish
 * APW prefix invariance, the stable fallback and that other limits are nonbinding.
 */
export function certifyBudgetPair({ left, right, dimensions }) {
  for (const trace of [left, right]) requireCount(trace.work, 'Mandatory work');
  const leftBefore = partition(left.incumbent, dimensions);
  const leftAfter = partition(left.installed, dimensions);
  const rightBefore = partition(right.incumbent, dimensions);
  const rightAfter = partition(right.installed, dimensions);
  const starts = [...new Set([0, left.work, right.work])].sort((a, b) => a - b);

  const intervals = starts.map((budget, index) => {
    const leftCommits = budget >= left.work;
    const rightCommits = budget >= right.work;
    return {
      from: budget,
      before: starts[index + 1] ?? null,
      leftCommits,
      rightCommits,
      predictionWitness: boxWitness(
        leftCommits ? leftAfter : leftBefore, rightCommits ? rightAfter : rightBefore,
      ),
    };
  });

  const commitDifference = intervals.find((interval) => interval.leftCommits !== interval.rightCommits);
  const predictionDifference = intervals.find((interval) => interval.predictionWitness !== null);
  return {
    observation: 'first mandatory commit and deployed binary predictor',
    commitEquivalent: commitDifference === undefined,
    predictionEquivalent: predictionDifference === undefined,
    commitWitnessBudget: commitDifference?.from ?? null,
    predictionWitnessBudget: predictionDifference?.from ?? null,
    intervals,
  };
}

/**
 * The scores must be fixed and finite. Each comparison is charged once and
 * the full linear scan and the shared mandatory prefix must be required.
 */
export function certifyOrdinalEnvelope({ population, incumbent, prefixWork, dimensions }) {
  requireCount(prefixWork, 'Common prefix work');
  if (!Array.isArray(population) || population.length === 0) throw new TypeError('Expected a non-empty population');
  const threshold = prefixWork + (population.length - 1);
  requireCount(threshold, 'Mandatory scan threshold');
  partition(incumbent, dimensions);

  let maximum = -Infinity;
  for (const member of population) {
    if (!Number.isFinite(member.fitness)) throw new TypeError('Fitness must be finite');
    maximum = Math.max(maximum, member.fitness);
  }

  const representatives = [];
  const classes = [];
  let witness = null;
  population.forEach((member, index) => {
    const boxes = partition(member.tree, dimensions);
    if (member.fitness !== maximum) return;
    let group = representatives.findIndex((previous) => boxWitness(previous, boxes) === null);
    if (group === -1) {
      group = classes.length;
      if (group === 1) witness = { ...boxWitness(representatives[0], boxes), memberIndices: [classes[0][0], index] };
      representatives.push(boxes);
      classes.push([]);
    }
    classes[group].push(index);
  });

  return {
    threshold,
    belowThreshold: 'common incumbent',
    atOrAboveThreshold: 'one maximiser under the chosen admissible ordinal order',
    functionalClassesAtOrAboveThreshold: classes,
    ordinalOrderInsensitive: classes.length === 1,
    predictionWitness: witness,
  };
}

/** Return a derived SDK v2 snapshot that compacts only the ordinal coordinate. */
export function compactOrdinals(snapshot) {
  const keys = [
    'schema_version', 'key', 'config', 'nextOrdinal', 'completedUpdates',
    'scoredThrough', 'failed', 'treatmentApplied', 'eventSerial', 'championOrdinal', 'population',
  ];
  if (snapshot === null || typeof snapshot !== 'object' || snapshot.schema_version !== 2 ||
      Object.keys(snapshot).length !== keys.length || keys.some((key) => !Object.hasOwn(snapshot, key)) ||
      snapshot.failed !== false || !Array.isArray(snapshot.population) ||
      snapshot.population.length === 0 || snapshot.population.length !== snapshot.config?.populationSize) {
    throw new TypeError('Expected the pinned warm SDK v2 snapshot envelope');
  }
  const ordinals = snapshot.population.map((member) => {
    requireCount(member.ordinal, 'Ordinal');
    return member.ordinal;
  });
  const ordered = [...new Set(ordinals)].sort((a, b) => a - b);
  requireCount(snapshot.nextOrdinal, 'Next ordinal');
  if (ordered.length !== ordinals.length || snapshot.nextOrdinal <= ordered.at(-1)) {
    throw new TypeError('Ordinal collision or allocator out of order');
  }
  const rank = new Map(ordered.map((ordinal, index) => [ordinal, index]));
  if (!rank.has(snapshot.championOrdinal)) throw new TypeError('Champion ordinal does not identify a tree');
  const result = structuredClone(snapshot);
  for (const member of result.population) member.ordinal = rank.get(member.ordinal);
  result.championOrdinal = rank.get(result.championOrdinal);
  result.nextOrdinal = result.population.length;
  return result;
}

const modes = new Map([
  ['pair', certifyBudgetPair], ['ordinals', certifyOrdinalEnvelope], ['compact', compactOrdinals],
]);

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [, , mode, inputPath, ...extra] = process.argv;
  if (!modes.has(mode) || !inputPath || extra.length > 0) {
    console.error('Usage: node certificate.mjs pair|ordinals|compact <input.json>');
    process.exitCode = 2;
  } else {
    try {
      const input = JSON.parse(readFileSync(inputPath === '-' ? 0 : inputPath, 'utf8'));
      console.log(JSON.stringify(modes.get(mode)(input), null, 2));
    } catch (error) {
      console.error(error.message);
      process.exitCode = 1;
    }
  }
}
