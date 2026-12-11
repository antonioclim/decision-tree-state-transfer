"""Verify the S21 archived-count extracts without starting an experiment."""

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import sys


RESEARCH_SHA = '6d3f23fe111bb7826ce22757b9a93bed3dffc7ccc87ad4011ac83fbc81e47149'
ENGINE_SHA = 'b7b82ec0c05a8711ce5b6779d28b1c71808e6a4102cfd71022a0f5944fa1a6f9'
EVIDENCE = 's21_evidence.json'
STAGES = {
    'stock_calibration': ('recurrence', 'CAL', 1, ()),
    'full_prefix_scale16': ('recurrence/reduced_scale16', 'PILOT', 3, (0, 1)),
    'short_prefix_scale16': ('recurrence/shortprefix_scale16', 'PILOT', 3, (0, 1, 2)),
}
WORLDS = ('return', 'new')
ARMS = ('PERSIST', 'POPULATION-RESEED')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def paired_values(case, horizon):
    values = []
    for world in WORLDS:
        for arm in ARMS:
            cell = case['outcomes'][world][arm]
            require(cell['status'] == 'COMPLETE' and cell['treatment_applied'] is True
                    and cell['source_parent_available'] is True and set(cell['failures'].values()) == {0}, 'Invalid completed branch')
            tally = cell['horizons'][str(horizon)]
            value = tally['errors']
            require(tally['predictions'] == horizon and type(value) is int and 0 <= value <= horizon, 'Invalid branch loss count')
            values.append(value)
    rp, rr, np, nr = values
    return values, (rr - rp) - (nr - np)


def verify(data):
    require(data['schema'] == 's21-archive-extract-v1' and data['research_archive_sha256'] == RESEARCH_SHA
            and data['companion_source_sha256'] == ENGINE_SHA and set(data['stages']) == set(STAGES), 'Evidence binding differs')
    parent_bindings = data['scoped_source_member_sha256']
    require(all(re.fullmatch(r'[0-9a-f]{64}', value) for value in parent_bindings.values()), 'Invalid archived member pin')
    checks = {}
    for label, (root, prefix, attempts, completed) in STAGES.items():
        stage = data['stages'][label]
        plan = stage['plan']
        closure = stage['closure']
        require(stage['freeze_sha256'] == parent_bindings[f'{root}/freeze.json'], 'Unexpected freeze pin')
        require(len(stage['sources']) == attempts and plan['horizon'] == 2000, 'Attempt count or horizon differs')
        observed = []
        stopped = []
        for i, unit in enumerate(stage['sources']):
            require(unit['index'] == i, 'Source order differs')
            proc = unit['process']
            require(proc['timeout_s'] == plan['timeout_per_unit_s'] and proc['elapsed_s'] > 0, 'Process timing differs')
            if i not in completed:
                require('result' not in unit and proc['status'] == 'TIMEOUT' and proc['elapsed_s'] > proc['timeout_s'],
                        'Unexpected terminal status for incomplete source')
                milestones = unit['partial_milestones']
                expected = ['source_verified'] if prefix == 'CAL' else ['source_verified', 'parent_verified', 'arm_finished', 'arm_finished']
                require([e['milestone'] for e in milestones] == expected, 'Timeout milestone sequence differs')
                require([(e['arm'], e['world'], e['status'], e['accepted']) for e in milestones if e['milestone'] == 'arm_finished']
                        == ([] if prefix == 'CAL' else [(arm, 'return', 'COMPLETE', True) for arm in ARMS]),
                        'Timeout branch milestones differ')
                stopped.append({'source': i, 'elapsed_seconds': round(proc['elapsed_s'], 3), 'milestones': milestones})
                continue
            require(proc['exit_code'] == 0 and proc['elapsed_s'] < proc['timeout_s'], 'Completed source process status differs')
            case = unit['result']
            require(case['status'] == 'COMPLETE_PROCEDURE' and case['record_frozen_sha256'] == stage['freeze_sha256'],
                    'Completed record differs from its protocol binding')
            parent, reset, source = (case[k] for k in ('parent', 'reseed_before_update', 'source'))
            require(source['common_prefix_rows'] == plan['checkpoint_after_reveal']
                    and source['common_prefix_label_sha256'] == parent['source_prefix_sha256']
                    and parent['parent_retained_after_budget_exhaustion'] == 0, 'Parent binding or budget status differs')
            require(reset['champion_sha256'] == parent['champion_sha256']
                    and reset['population_multiset_sha256'] == parent['population_multiset_sha256']
                    and reset['next_ordinal'] == plan['population_size_override'] and reset['scored_through'] is None
                    and reset['last_update_is_null'] is True and reset['parents_all_empty'] is True
                    and reset['ordinals_are_canonical'] is True and reset['treatment_applied'] is False
                    and all(reset[k] == 0 for k in ('completed_updates', 'event_serial', 'inherited_individual_id_overlap',
                                                   'inherited_provenance_id_overlap', 'inherited_token_overlap')), 'Reseed invariants differ')
            counts, delta = paired_values(case, 2000)
            early_counts, early_delta = paired_values(case, 500)
            require(all(x <= y for x, y in zip(early_counts, counts, strict=True)), '500-row count exceeds full horizon')
            observed.append({'source': i, 'errors_2000': counts, 'errors_500': early_counts,
                             'interaction_2000_errors': delta, 'interaction_500_errors': early_delta,
                             'clean_disagreements_2000': source['clean_future_disagreements']})
        if prefix == 'CAL':
            require(closure['status'] == 'STOPPED_NO_HOLDOUT_ESTIMATE' and closure['selected_n'] is None
                    and closure['valid_holdout_records_before_stop'] == 0, 'Stock holdout status differs')
        elif label == 'full_prefix_scale16':
            require(closure['status'] == 'STOPPED_NO_PILOT_ESTIMATE' and closure['valid_preceding_sources'] == len(observed)
                    and len(observed) < plan['frozen_source_count'], 'Full-prefix cohort status differs')
        else:
            require(closure['status'] == 'COMPLETE_SHORTPREFIX_WITNESS'
                    and closure['n'] == len(observed) == plan['frozen_source_count'], 'Short-prefix cohort status differs')
        checks[label] = {'case_results': observed, 'completed_sources': len(observed), 'planned_sources': plan['frozen_source_count'],
                         'verified_branch_counts': 4 * len(observed), 'timeouts': stopped, 'status': closure['status'],
                         'mean_interaction_loss': None, 'first_500_mean_interaction_loss': None}
    short = checks['short_prefix_scale16']
    n = short['completed_sources']
    mean = Fraction(sum(u['interaction_2000_errors'] for u in short['case_results']), n * 2000)
    short['mean_interaction_loss'] = str(mean)
    short['first_500_mean_interaction_loss'] = str(Fraction(sum(u['interaction_500_errors'] for u in short['case_results']), n * 500))
    radius = 4 * math.sqrt(math.log(2 / 0.05) / (2 * n))
    short['bounded_95_interval_given_independent_source_draws'] = [max(-2, float(mean) - radius), min(2, float(mean) + radius)]
    return {'status': 'PASS_S21_SAVED_RECURRENCE_ARITHMETIC', 'learner_calls': 0, 'stages': checks}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        evidence = json.loads(Path(__file__).with_name(EVIDENCE).read_bytes())
        result = verify(evidence)
        result['exact_source_archive_compared'] = False
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({'status': 'FAIL_S21_EVIDENCE_CHECK', 'reason': str(error)}, sort_keys=True), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
