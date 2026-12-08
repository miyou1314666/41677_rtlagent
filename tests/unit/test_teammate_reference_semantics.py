"""Frozen teammate reference designs remain accepted by integrated source rules.

These are developer-authored examples, not official tasks or a functional score.
"""

import json
from pathlib import Path
import unittest

from agent.solver.stages import decompose_problem
from agent.verification.rtl import review_semantics, review_text


class TeammateReferenceSemanticsTests(unittest.TestCase):
    def test_archived_first_sample_shadow_is_still_rejected(self):
        fixtures = Path(__file__).resolve().parents[1] / 'fixtures'
        cases = json.loads((fixtures / 'teammate_reference_semantics.json').read_text(encoding='utf-8'))['cases']
        case = next(c for c in cases if c['task_id'] == 't24_sync_minmax_tracker')
        source = (fixtures / 'ablation_judge_vivado/sampled_extrema_shadow_mutant.sv').read_text(encoding='utf-8')
        features = decompose_problem(case['prompt'], case['interface'])['retrieval_features']
        checks = dict(review_semantics(source, case['prompt'], 'TopModule', features=features))
        self.assertEqual(checks['same_edge_next_shadow'].status, 'failed')
        self.assertEqual(checks['same_edge_next_shadow'].evidence['diagnostic_code'],
                         'FODEX-STATIC-NBA-NEXT-SHADOW-001')

    def test_all_thirty_reference_designs_are_not_rejected(self):
        path = Path(__file__).resolve().parents[1] / 'fixtures/teammate_reference_semantics.json'
        cases = json.loads(path.read_text(encoding='utf-8'))['cases']
        self.assertEqual(len(cases), 30)
        seen = set()
        for case in cases:
            with self.subTest(task=case['task_id']):
                features = decompose_problem(case['prompt'], case['interface'])['retrieval_features']
                checks = review_semantics(case['source'], case['prompt'], 'TopModule', features=features)
                seen.update(name for name, _ in checks)
                results = review_text(case['source'], case['prompt'], case['interface'],
                                      'TopModule', features=features) + tuple(r for _, r in checks)
                for result in results:
                    if result is not None:
                        self.assertNotEqual(result.status, 'failed', result.summary)
        self.assertTrue({'bcd_increment_encoding', 'arithmetic_right_shift_signedness',
                         'handshake_timeout_progress', 'serial_transmitter_progress',
                         'sequence_match_reachability', 'same_edge_next_shadow'} <= seen)
