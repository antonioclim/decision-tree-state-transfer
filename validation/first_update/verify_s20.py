"""Verify the S20 first-update evidence projection without loading a learner."""

import argparse
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path
import struct
import sys


FIXTURE = Path(__file__).with_name('s20_evidence.json')
COMPONENTS = {'sample_predicate_test', 'label_count_update', 'threshold_sort_comparison',
              'node_record_write', 'rng_variate', 'candidate_score_accumulation', 'selection_comparison'}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def read_tree(raw, dimension):
    if raw['type'] == 'leaf':
        require(set(raw) == {'type', 'action'} and type(raw['action']) is int and raw['action'] in (0, 1),
                'Invalid binary leaf')
        return (raw['action'],), 1
    require(set(raw) == {'type', 'feature', 'threshold_bits', 'left', 'right'} and raw['type'] == 'split',
            'Invalid split schema')
    feature = raw['feature']
    threshold = struct.unpack('>d', bytes.fromhex(raw['threshold_bits']))[0]
    require(type(feature) is int and 0 <= feature < dimension and math.isfinite(threshold), 'Invalid split')
    left, left_count = read_tree(raw['left'], dimension)
    right, right_count = read_tree(raw['right'], dimension)
    return (feature, threshold, left, right), 1 + left_count + right_count


def predict(tree, x):
    tests = 0
    while len(tree) != 1:
        feature, threshold, left, right = tree
        tree = left if x[feature] < threshold else right
        tests += 1
    return tree[0], tests


def leaf_boxes(tree, box):
    if len(tree) == 1:
        yield tree[0], box
    else:
        feature, threshold, left, right = tree
        lo, hi = box[feature]
        upper = min(hi, threshold)
        lower = max(lo, threshold)
        if lo < upper:
            yield from leaf_boxes(left, box[:feature] + ((lo, upper),) + box[feature + 1:])
        if lower < hi:
            yield from leaf_boxes(right, box[:feature] + ((lower, hi),) + box[feature + 1:])


def disagreement(left_boxes, right_boxes):
    for action_left, box_left in left_boxes:
        for action_right, box_right in right_boxes:
            if action_left == action_right:
                continue
            cut = [(max(a, c), min(b, d)) for (a, b), (c, d) in zip(box_left, box_right, strict=True)]
            if all(lo < hi for lo, hi in cut):
                return [0.0 if lo <= 0.0 < hi else lo for lo, hi in cut]
    return None


def class_sizes(boxes):
    representatives = []
    result = []
    for paths in boxes:
        for i, representative in enumerate(representatives):
            if disagreement(paths, representative) is None:
                result[i] += 1
                break
        else:
            representatives.append(paths)
            result.append(1)
    return result


def sha_predictions(tree, probes):
    predictions = [predict(tree, x)[0] for x in probes]
    return digest(json.dumps(predictions, separators=(',', ':')).encode())


def apw(row):
    values = row['apw_components']
    require(set(values) == COMPONENTS and all(type(v) is int and v >= 0 for v in values.values())
            and sum(values.values()) == row['apw'], 'APW ledger does not balance')
    require(values['rng_variate'] == values['node_record_write'] == 0, 'Unexpected work outside fixed scoring')
    return values


def audit_case(name, case):
    expected_size, expected_rows, dimension, checkpoint = (2, 2, 1, 2) if name == 'MINIMAL' else (150, 500, 8, 10000)
    require(case['dimension'] == dimension and case['checkpoint'] == checkpoint, 'Case design differs')
    population = case['population']
    rows = case['rows']
    require(len(population) == expected_size and len(rows) == expected_rows, 'Invalid population or window size')
    require(all(i == index and type(y) is int and y in (0, 1) and len(x) == dimension and all(map(math.isfinite, x))
                for i, (index, x, y) in enumerate(rows, checkpoint - expected_rows + 1)), 'Wrong revealed window')
    require(type(case['penalty']) in (int, float) and math.isfinite(case['penalty']) and case['penalty'] >= 0,
            'Invalid penalty')
    probes = [x for _, x, _ in rows] if name == 'LC1' else [[0], [1]]
    trees = [read_tree(tree, dimension) for tree in population]
    partitions = [tuple(leaf_boxes(tree, ((-sys.float_info.max, math.inf),) * dimension)) for tree, _ in trees]
    require(all(partitions), 'Tree has no finite leaf')
    scores = []
    test_count = 0
    n0 = sum(y == 0 for _, _, y in rows)
    n1 = len(rows) - n0
    for tree, nodes in trees:
        correct = [0, 0]
        for _, x, y in rows:
            prediction, tests = predict(tree, x)
            correct[y] += int(prediction == y)
            test_count += tests
        balanced = 0.5 * (correct[0] / n0 + correct[1] / n1) if n0 and n1 else sum(correct) / len(rows)
        scores.append(balanced - case['penalty'] * nodes)
    maximum = max(scores)
    top = [i for i, score in enumerate(scores) if score == maximum]
    sizes = class_sizes([partitions[i] for i in top])
    require((len(top), sizes, struct.pack('>d', maximum).hex()) ==
            ((2, [1, 1], '3fdffbe76c8b4396') if name == 'MINIMAL' else (121, [121], '3fece978d4fdf3b6')),
            'The maximum or exact function classes differ')
    order, swap = (case['ordinals'][label] for label in ('BASELINE', 'SWAP'))
    initial = case['incumbent']
    require(all(len(s) == expected_size and all(type(v) is int and v >= 0 for v in s) for s in (order, swap))
            and len(set(order)) == expected_size and sorted(order) == sorted(swap), 'Wrong ordinal set')
    changed = [i for i, (a, b) in enumerate(zip(order, swap, strict=True)) if a != b]
    require(len(changed) == 2 and initial in changed, 'The swap must exchange the incumbent with one other member')
    require(abs(sum(v < order[changed[0]] for v in order) - sum(v < order[changed[1]] for v in order)) == 1,
            'The swapped ranks are not adjacent')
    ranks = {ordinal: rank for rank, ordinal in enumerate(sorted(order))}
    require(all((a < b) == (ranks[a] < ranks[b]) for a, b in combinations(order, 2)), 'Dense compaction changes order')
    winners = [min(top, key=ordinals.__getitem__) for ordinals in (order, swap)]
    require(winners[0] == initial and winners[1] != initial, 'Wrong incumbent and swap winner indices')

    expected = {'sort': [12, 12] if name == 'MINIMAL' else [369783, 369887],
                'scan': [12, 12] if name == 'MINIMAL' else [369681, 369681]}
    reports = case['archives']
    non_selection = None
    for selector, totals in expected.items():
        for i, label in enumerate(('BASELINE', 'SWAP')):
            row = reports[selector][label]
            counts = apw(row)
            require(row['apw'] == totals[i] and row['winner'] == winners[i], 'Wrong archived threshold or winner')
            require(row['commit'] and row['rounds'] == 0 and row['arm'] == 'PERSIST' and row['exhausted_axis'] is None
                    and row['cpu_cap_ns'] is None, 'Outside the mandatory-only claim scope')
            require(counts['sample_predicate_test'] == test_count and
                    counts['label_count_update'] == counts['candidate_score_accumulation'] == expected_size * expected_rows,
                    'Recomputed path or score work differs')
            if selector == 'scan':
                require(counts['selection_comparison'] == expected_size - 1, 'Scan comparison count differs')
            else:
                reported = (1, 1) if name == 'MINIMAL' else (251, 355)
                require(counts['selection_comparison'] == reported[i], 'Full-sort comparison record differs')
            base = {k: v for k, v in counts.items() if k != 'selection_comparison'}
            if non_selection is None:
                non_selection = base
            require(base == non_selection, 'Non-selection work differs across retained traces')

    witness = disagreement(partitions[winners[0]], partitions[winners[1]])
    require(witness == ([0.0] if name == 'MINIMAL' else None), 'Wrong finite predictor witness')
    if witness is not None:
        require([predict(trees[i][0], witness)[0] for i in winners] == [0, 1], 'Witness labels differ')
    n_disagree = sum(predict(trees[winners[0]][0], x)[0] != predict(trees[winners[1]][0], x)[0] for x in probes)
    require(n_disagree == (2 if name == 'MINIMAL' else 0), 'Probe comparisons differ')
    replay = {label: {} for label in ('BASELINE', 'SWAP')}
    for row in case['native_receipt']:
        branch, label = row['branch'], row['witness']
        require(label not in replay[branch], 'Duplicate historical boundary call')
        replay[branch][label] = row
    for i, branch in enumerate(('BASELINE', 'SWAP')):
        recorded = replay[branch]
        require(set(recorded) == {'W_MINUS_ONE', 'W', 'W_ORDER_RELABELLED'}, 'Boundary calls missing')
        threshold = expected['scan'][i]
        archive = reports['scan'][branch]
        for label, row in recorded.items():
            fail = label == 'W_MINUS_ONE'
            mapped = label == 'W_ORDER_RELABELLED'
            cap = threshold - int(fail)
            counts = apw(row)
            require(row['cap'] == row['apw'] == cap and row['commit'] is not fail and row['rounds'] == 0,
                    'Historical boundary outcome differs')
            require((row['exhausted_axis'], row['scratch_discarded']) == (('APW', True) if fail else (None, False))
                    and counts['selection_comparison'] == expected_size - (2 if fail else 1),
                    'Historical failure semantics differ')
            require({k: v for k, v in counts.items() if k != 'selection_comparison'} == non_selection,
                    'Historical non-selection work differs')
            require(row['winner'] == (initial if fail else winners[i]), 'Historical commit installed a different winner')
            require(row['pre_prediction_sha256'] == sha_predictions(trees[initial][0], probes)
                    and row['post_prediction_sha256'] == sha_predictions(trees[row['winner']][0], probes),
                    'Historical predictions fail recomputation')
            ordinals = (order, swap)[i]
            if mapped:
                compact = {v: 2 * j + 1 for j, v in enumerate(sorted(ordinals))}
                ordinals = [compact[v] for v in ordinals]
            require(row['before_champion_ordinal'] == ordinals[initial]
                    and row['installed_champion_ordinal'] == ordinals[row['winner']], 'Historical champion rank differs')
            require(row['archived_pre_sha256'] == archive['pre_sha256']
                    and row['archived_success_sha256'] == archive['post_sha256'], 'Historical archive links differ')
            require(row['success_bytes_match'] == (not fail and not mapped)
                    and (row['post_sha256'] == archive['post_sha256']) == row['success_bytes_match'],
                    'Historical post-snapshot binding differs')
            require(row['event_serial'][1] == row['event_serial'][0] + 1
                    and row['completed_updates'][1] == row['completed_updates'][0] + int(not fail)
                    and row['scored_through'][1] == (row['scored_through'][0] if fail else checkpoint),
                    'Historical counters differ')
    return {'archived_costs': expected, 'top_individuals': len(top), 'function_class_sizes': sizes,
            'winning_indices': winners, 'prediction_witness': witness, 'probe_disagreements': n_disagree,
            'full_sort_commit_disagreement_inclusive': [369783, 369886] if name == 'LC1' else None,
            'rank_pairs': expected_size * (expected_size - 1) // 2, 'historical_native_calls_checked': len(case['native_receipt'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', nargs='?', default=FIXTURE, type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.fixture.read_bytes())
        require(set(data['cases']) == {'MINIMAL', 'LC1'}, 'Unexpected evidence projection cases')
        results = {name: audit_case(name, case) for name, case in data['cases'].items()}
    except (OSError, ValueError, KeyError, TypeError, IndexError, struct.error) as error:
        print(json.dumps({'status': 'FAIL_S20_STATIC', 'reason': str(error)}, sort_keys=True), file=sys.stderr)
        return 1
    print(json.dumps({'status': 'PASS_S20_STATIC', 'learner_calls': 0, 'cases': results}, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
