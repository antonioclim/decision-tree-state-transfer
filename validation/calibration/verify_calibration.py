"""Recompute the four fixed-score LC1 DEV calibration cases in Section S22.4."""

import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import struct
import sys
from zipfile import BadZipFile, ZipFile


RELEASE = {
    'source': (19897496, 'b7b82ec0c05a8711ce5b6779d28b1c71808e6a4102cfd71022a0f5944fa1a6f9'),
    'evidence': (10124716, '8058e2327df18aca4b142090cc2a88e3ce05f1f9e9998d3ae192fc506b58e079'),
}
SOURCE_PINS = {
    'learner.mjs': '84d2049424ad3847e4e5d04a47df093471dedaaa53de89e7cc7b4e50691a6167',
    'trees.mjs': 'f210ecb535518192c945785cfdf02ccee3a890f7c4e9ef99c9b4005d8760adf9',
    'work.mjs': 'e9a2d4f299d6691bc937d4250391cd7e28e9de319c19304f3651d307a230c4ce',
}
EXPECTED_SHA256 = '10f6067a7249e8a87ffa33d13954768f01793c66614ce7306349808f25c3bbbb'
CASES = [(bank, cut) for bank in ('CALIB_0', 'CALIB_1') for cut in (10_000, 20_000)]
LC1 = 'evidence/LC1/'
DIMENSION = 8


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(raw):
    return sha256(raw).hexdigest()


def open_release(path, role):
    size, expected_sha = RELEASE[role]
    with path.open('rb') as stream:
        raw = stream.read(size + 1)
    require(len(raw) == size and digest(raw) == expected_sha, f'{role} archive differs from v1.5.0 size or SHA-256')
    return ZipFile(BytesIO(raw))


def read_unique(archive, name):
    require(archive.namelist().count(name) == 1, f'Expected one ZIP member {name}')
    return archive.read(name)


def lc1_reader(evidence):
    lines = read_unique(evidence, 'SHA256SUMS.txt').decode('utf-8').splitlines()
    sums = {}
    for line in filter(None, lines):
        checksum, name = line.split(maxsplit=1)
        require(name not in sums, f'Duplicate checksum for {name}')
        sums[name] = checksum
    name = LC1 + 'PUBLIC_MANIFEST.json'
    raw = read_unique(evidence, name)
    require(digest(raw) == sums[name], 'LC1 manifest SHA-256 differs')
    entries = json.loads(raw)['files']
    pins = {row['path']: (row['bytes'], row['sha256']) for row in entries}
    require(len(pins) == len(entries), 'Duplicate LC1 manifest member')

    def read(name):
        raw = read_unique(evidence, LC1 + name)
        size, checksum = pins[name]
        require(len(raw) == size and digest(raw) == checksum == sums[LC1 + name], f'LC1 seal differs for {name}')
        return raw

    return read


def attest_source(source, read_lc1):
    entries = json.loads(read_lc1('WORKER/SOURCE_CODE_IDENTITIES.json'))['files']
    pins = {row['path']: (row['bytes'], row['sha256']) for row in entries}
    require(len(pins) == len(entries), 'Duplicate worker source member')
    for name, checksum in SOURCE_PINS.items():
        raw = read_unique(source, 'assets/code/confirmatory/' + name)
        require(digest(raw) == checksum and pins['sdk/' + name] == (len(raw), checksum), f'Worker source seal differs for {name}')


def decode_tree(raw):
    if raw['type'] == 'leaf':
        action = raw['action']
        require(type(action) is int and action in (0, 1), 'Invalid binary leaf')
        return ('leaf', action), 1
    feature = raw['feature']
    threshold = struct.unpack('>d', bytes.fromhex(raw['threshold_bits']))[0]
    require(raw['type'] == 'split' and type(feature) is int and 0 <= feature < DIMENSION
            and math.isfinite(threshold), 'Invalid finite binary64 split')
    left, left_count = decode_tree(raw['left'])
    right, right_count = decode_tree(raw['right'])
    return ('split', feature, threshold, left, right), 1 + left_count + right_count


def predict(node, features):
    while node[0] == 'split':
        _, feature, threshold, left, right = node
        node = left if features[feature] < threshold else right
    return node[1]


def leaf_boxes(node, box):
    if node[0] == 'leaf':
        yield node[1], box
    else:
        _, feature, threshold, left, right = node
        lo, hi = box[feature]
        upper = min(hi, threshold)
        lower = max(lo, threshold)
        if lo < upper:
            yield from leaf_boxes(left, box[:feature] + ((lo, upper),) + box[feature + 1:])
        if lower < hi:
            yield from leaf_boxes(right, box[:feature] + ((lower, hi),) + box[feature + 1:])


def disagreement(left, right):
    """Find the first contrary leaf intersection in the finite binary64 domain."""
    if left == right:
        return None
    domain = ((-sys.float_info.max, math.inf),) * DIMENSION
    right_boxes = tuple(leaf_boxes(right, domain))
    for action_left, box_left in leaf_boxes(left, domain):
        for action_right, box_right in right_boxes:
            if action_left == action_right:
                continue
            overlap = [(max(a, c), min(b, d)) for (a, b), (c, d) in zip(box_left, box_right, strict=True)]
            if all(lo < hi for lo, hi in overlap):
                point = [0.0 if lo <= 0.0 < hi else lo for lo, hi in overlap]
                require(all(map(math.isfinite, point)), 'Disagreement witness must be finite')
                actions = [predict(left, point), predict(right, point)]
                require(actions == [action_left, action_right], 'Disagreement witness replay failed')
                return {'dimension': DIMENSION, 'actions_incumbent_then_winner': actions,
                        'sha256': digest(struct.pack('>8d', *point))}
    return None


def score_population(snapshot, rows):
    config = snapshot['config']
    population = sorted(snapshot['population'], key=lambda member: member['ordinal'])
    ordinals = [member['ordinal'] for member in population]
    require(len(population) == config['populationSize'] == 150 and config['featureCount'] == DIMENSION,
            'Unexpected calibration population shape')
    require(all(type(o) is int and 0 <= o < snapshot['nextOrdinal'] for o in ordinals)
            and len(set(ordinals)) == len({member['id'] for member in population}) == 150
            and snapshot['championOrdinal'] in ordinals, 'Invalid population identities or incumbent')
    penalty = config['complexityPenalty']
    require(type(penalty) in (float, int) and math.isfinite(penalty) and penalty >= 0, 'Invalid complexity penalty')
    classes = Counter(row['y'] for row in rows)
    require(set(classes) == {0, 1}, 'Expected a revealed window containing both classes')
    scores = []
    for rank, member in enumerate(population, start=1):
        tree, nodes = decode_tree(member['tree'])
        correct = [0, 0]
        for row in rows:
            label = row['y']
            correct[label] += int(predict(tree, row['x']) == label)
        # Match the order of the binary64 calculations in the pinned source.
        balanced = 0.5 * (correct[0] / classes[0] + correct[1] / classes[1])
        scores.append((balanced - penalty * nodes, rank, member['ordinal'], tree, correct, nodes))
    return scores, [classes[0], classes[1]]


def inspect_case(read_lc1, bank, checkpoint):
    stem = f'WORKER/{bank}_C{checkpoint}'
    member = stem + '_PARENT_PACKET.json'
    raw = read_lc1(member)
    checksum = digest(raw)
    packet = json.loads(raw)
    cut = json.loads(read_lc1(stem + '_CUT.json'))
    manifest = json.loads(read_lc1(f'WORKER/{bank}_SOURCE_MANIFEST.json'))['manifest']
    cert, snapshot, rows = (packet[key] for key in ('certificate', 'snapshot', 'rows'))
    require(cut['parent_packet'] == {'path': member.rsplit('/', 1)[-1], 'bytes': len(raw), 'sha256': checksum}
            and cut['parent_certificate'] == cert, 'Cut and packet binding differs')
    require((manifest['id'], manifest['partition'], manifest['split'], manifest['CONF_or_EXT_access'])
            == (bank, 'DEV', 'CALIB', False), 'Expected original DEV/CALIB admission')
    for key in ('source_address', 'source_key_hex', 'optimizer_address', 'optimizer_key_hex'):
        require(manifest[key] == cert[key], f'Source manifest and certificate disagree on {key}')
    require(snapshot['schema_version'] == 2 and snapshot['key'] == cert['optimizer_key_hex']
            and not snapshot['failed'] and not snapshot['treatmentApplied'], 'Snapshot state or identity differs')
    require(snapshot['config'] == cert['parent_config'] and snapshot['completedUpdates'] == cert['completed_updates']
            and cert['snapshot_before_cut_adaptation'] and cert['no_fabricated_age_or_old_snapshot_restore'],
            'Snapshot config or update phase differs')
    require(cert['checkpoint'] == cert['revealed_through'] == cut['checkpoint'] == checkpoint
            and cert['scored_through'] == snapshot['scoredThrough'] == checkpoint - 100, 'Checkpoint seam differs')
    require([row['index'] for row in rows] == list(range(checkpoint - 499, checkpoint + 1)), 'Wrong revealed window')
    require(all(len(row['x']) == DIMENSION and all(type(v) in (int, float) and math.isfinite(v) for v in row['x'])
                and type(row['y']) is int and row['y'] in (0, 1) for row in rows), 'Invalid binary64 rows or labels')

    scores, classes = score_population(snapshot, rows)
    total_nodes = sum(item[5] for item in scores)
    require(total_nodes == cert['verification']['checked_node_occurrences'], 'Archived node census differs')
    maximum = max(item[0] for item in scores)
    maxima = [item for item in scores if item[0] == maximum]
    winner = maxima[0]  # scores are in ascending ordinal order
    incumbent = next(item for item in scores if item[2] == snapshot['championOrdinal'])
    representatives = []
    for _, _, _, tree, _, _ in maxima:
        if all(disagreement(other, tree) is not None for other in representatives):
            representatives.append(tree)
    witness = disagreement(incumbent[3], winner[3])
    return {
        'packet_sha256': checksum,
        'revealed_window_inclusive': [checkpoint - 499, checkpoint],
        'revealed_rows_sha256': digest(b''.join(struct.pack('>8dB', *row['x'], row['y']) for row in rows)),
        'class_counts': classes,
        'tree_count': len(scores),
        'validated_tree_nodes': total_nodes,
        'maximum_fitness_binary64_bits': struct.pack('>d', maximum).hex(),
        'maximiser_count': len(maxima),
        'maximiser_function_classes': len(representatives),
        'nominal_winner_class_correct': winner[4],
        'nominal_winner_rank_1_based': winner[1],
        'nominal_winner_ordinal': winner[2],
        'incumbent_rank_1_based': incumbent[1],
        'incumbent_ordinal': incumbent[2],
        'same_finite_binary64_function': witness is None,
        'disagreement_witness': witness,
        'archived_local_challenger_cut_eligible': cut['eligible'],
        'archived_scientific_admission': cert['verification']['scientific_admission'],
    }


def verify(source_path, evidence_path):
    info = sys.float_info
    require((info.radix, info.mant_dig, info.max_exp) == (2, 53, 1024), 'The verifier requires binary64 Python floats')
    expected_path = Path(__file__).with_name('expected_calibration.json')
    raw = expected_path.read_bytes()
    require(digest(raw) == EXPECTED_SHA256, 'Expected comparison fixture SHA-256 differs')
    expected = json.loads(raw)
    names = {f'{bank}_C{cut}' for bank, cut in CASES}
    require(set(expected) == names, 'Unexpected case set in comparison fixture')
    results = {}
    with open_release(source_path, 'source') as source, open_release(evidence_path, 'evidence') as evidence:
        read_lc1 = lc1_reader(evidence)
        attest_source(source, read_lc1)
        for bank, cut in CASES:
            name = f'{bank}_C{cut}'
            current = inspect_case(read_lc1, bank, cut)
            require(current == expected[name], f'Recomputed observables differ for {name}')
            results[name] = current
    return {
        'status': 'PASS_STATIC_S22_4_CALIBRATION',
        'source_sha256': RELEASE['source'][1],
        'evidence_sha256': RELEASE['evidence'][1],
        'cases': results,
        'underlying_native_input_recompared': False,
        'native_learner_calls': 0,
        'replayed_updates': 0,
        'post_checkpoint_rows_read': 0,
        'new_apw_thresholds_estimated': 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Exact v1.5.0 source ZIP')
    parser.add_argument('evidence', type=Path, help='Exact v1.5.0 evidence ZIP')
    args = parser.parse_args()
    try:
        result = verify(args.source, args.evidence)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, struct.error, BadZipFile) as error:
        print(json.dumps({'status': 'FAIL_STATIC_S22_4_CALIBRATION', 'reason': str(error)}, sort_keys=True), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
