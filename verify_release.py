"""Verify the supplement and recalculate scoped evidence from a clean extraction."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys


SOURCE_ARCHIVE = 'ANDREI_1_5_0_SOURCE_PREPARED_R2.zip'
EVIDENCE_ARCHIVE = 'ANDREI_1_5_0_EVIDENCE_RIGHTS_RECORDED_R1.zip'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify_inventory(root):
    entries = {}
    for line in (root / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines():
        checksum, name = line.split('  ', 1)
        path = root / name
        require(name not in entries and path.resolve().is_relative_to(root)
                and not path.is_symlink() and path.is_file(), f'Unexpected file {name}')
        require(sha256(path.read_bytes()).hexdigest() == checksum, f'SHA-256 differs for {name}')
        entries[name] = checksum
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    require(actual == set(entries) | {'SHA256SUMS.txt'}, 'Extracted file list differs from the manifest')
    inventory = json.loads((root / 'INVENTORY.json').read_bytes())
    members = inventory['files']
    require(set(entries) == set(members) | {'INVENTORY.json'}, 'Inventory coverage differs')
    for name, metadata in members.items():
        require(metadata['sha256'] == entries[name] and metadata['bytes'] == (root / name).stat().st_size,
                f'Inventory record differs for {name}')
    return len(actual)


def invoke(command, cwd):
    return subprocess.run(command, cwd=cwd, capture_output=True, check=True, timeout=120)


def verify_science(root, archives):
    require(sys.version_info >= (3, 11), 'Python 3.11 or later is required')
    node = shutil.which('node')
    require(node is not None, 'Node.js 22 or later is required on PATH')
    node_version = invoke([node, '--version'], root).stdout.decode('ascii').strip()
    require(int(node_version.removeprefix('v').split('.')[0]) >= 22, 'Node.js 22 or later is required')
    cert = root / 'certificate'
    tests = invoke([node, '--test', 'check_certificate.mjs', 'check_ordinal_radius.mjs'], cert)
    sample = json.loads(invoke([node, 'run_example.mjs'], cert).stdout)
    def python_check(relative, expected_status, arguments=()):
        process = invoke([sys.executable, '-I', '-S', '-B', str(root / relative), *arguments], root)
        result = json.loads(process.stdout)
        require(not process.stderr and result['status'] == expected_status, f'Unexpected result from {relative}')
        return result
    s20 = python_check('validation/first_update/verify_s20.py', 'PASS_S20_STATIC')
    s21 = python_check('validation/recurrence/verify_s21.py', 'PASS_S21_SAVED_RECURRENCE_ARITHMETIC')
    require(s20['learner_calls'] == s21['learner_calls'] == 0, 'Unexpected learner calls')
    result = {
        'status': 'PASS_FIXTURES_AND_SAVED_EVIDENCE',
        'node': node_version,
        'certificate_tests': tests.stdout.decode('utf-8').splitlines(),
        'certificate_example': sample,
        's20': s20,
        's21': s21,
        's22_calibration': None,
    }
    if archives is not None:
        calibration = python_check(
            'validation/calibration/verify_calibration.py', 'PASS_STATIC_S22_4_CALIBRATION',
            [str(archives / SOURCE_ARCHIVE), str(archives / EVIDENCE_ARCHIVE)],
        )
        require(len(calibration['cases']) == 4 and calibration['native_learner_calls'] == 0,
                'Unexpected calibration scope')
        result.update(status='PASS_SUPPLEMENT', s22_calibration=calibration)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--manifest-only', action='store_true', help='Verify inventory and hashes only')
    mode.add_argument('--fixtures-only', action='store_true', help='Run the certificate and S20–S21 checks')
    mode.add_argument('--archives', type=Path, help='Run all checks with the two ZIPs in this directory')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    try:
        count = verify_inventory(root)
        result = {'status': 'PASS_MANIFEST'}
        if not args.manifest_only:
            result = verify_science(root, args.archives.resolve() if args.archives else None)
        result['verified_files'] = count
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        detail = error.stderr.decode('utf-8', errors='replace').strip() if getattr(error, 'stderr', None) else str(error)
        print(json.dumps({'status': 'FAIL_SUPPLEMENT', 'error': detail}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
