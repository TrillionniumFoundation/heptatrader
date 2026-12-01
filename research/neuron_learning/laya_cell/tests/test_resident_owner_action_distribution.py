"""Manufactured callback-output/owner schema controls; no model or GPU call."""
import ast
from copy import deepcopy
import inspect
import math
from types import SimpleNamespace
import unittest

from laya_cell import resident_owner as owner
from laya_cell import resident_owner_predict as predictor
from laya_cell.integrity import ContractError


class SelectedActionDistributionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Execute the real callback's final dictionary, without its inference.
        function = ast.parse(inspect.getsource(predictor.predict_payload)).body[0]
        result = function.body[-1]
        assert isinstance(result, ast.Return) and isinstance(result.value, ast.Dict)
        cls.current = compile(ast.Expression(result.value), '<callback-output>', 'eval')
        legacy = deepcopy(result.value)
        for index, key in enumerate(legacy.keys):
            if key.value == 'action_correct_probs':
                # This is the previous callback's exact field expression.
                legacy.values[index] = ast.parse("action['action_correct_probs']", mode='eval').body
                break
        else:
            raise AssertionError('callback action field missing')
        cls.legacy = compile(ast.fix_missing_locations(ast.Expression(legacy)),
                             '<legacy-callback-output>', 'eval')

    def setUp(self):
        self.candidate = {'candidate_id': 'c' * 64, 'base_id': 'b' * 64,
            'action_output_profile': 'MANUFACTURED_ACTION_PROFILE',
            'price_output_profile': 'MANUFACTURED_PRICE_PROFILE',
            'trained_until_ms': 900, 'created_at_ms': 800, 'parent_id': 'a' * 64,
            'objective': {'action_target': owner.ACTION_PARENT_TARGET},
            'closed_action_source_id': 'd' * 64, 'closed_action_source_sha256': 'e' * 64,
            'action_training_profile': {'profile_id': 'f' * 64, 'action_optimizer_admitted': True}}
        self.request = {'request_id': 'manufactured-single-row', 'expires_at_ms': 10000}
        self.context = {'candidate': self.candidate, 'base_id': self.candidate['base_id'],
            'request': self.request, 'row': {'state': {'manufactured': True}},
            'sample': {'anchor_ms': 1000, 'sample_id': 'a' * 64},
            'prefixes': [], 'source': {'manufactured': True},
            'prices': [1.] + [0.] * 6, 'raw': [1.] + [0.] * 6,
            'time': SimpleNamespace(time=lambda: 2.)}

    def report(self, probabilities):
        return {'action_correct_probs': probabilities, 'frozen_profile_id': 'f' * 64,
                'training_only_temperature': 2.0, 'model_or_trade_permission': False,
                'recommendations': ['MANUFACTURED_UNCHANGED_RECOMMENDATION']}

    def output(self, report, *, legacy=False):
        code = self.legacy if legacy else self.current
        return eval(code, predictor.__dict__, {**self.context, 'action': report})

    def consume(self, output):
        owner._output(output, self.request, {'candidate': self.candidate}, 2001)

    def test_single_row_probabilities_pass_owner_probability_contract(self):
        for probability in (.2, .9, 0., 1.):
            with self.subTest(probability=probability):
                report = self.report([probability]); saved = deepcopy(report)
                previous = self.output(report, legacy=True)
                with self.assertRaisesRegex(ContractError, 'LAYA_PRODUCT_PROBABILITIES'):
                    self.consume(previous)
                output = self.output(report)
                self.assertEqual(output['action_correct_probs'], [probability, 1-probability])
                self.consume(output)
                self.assertEqual(report, saved)
                self.assertEqual({k: v for k, v in previous.items() if k != 'action_correct_probs'},
                                 {k: v for k, v in output.items() if k != 'action_correct_probs'})
                self.assertIs(output['action_head_is_trade_permission'], False)
                self.assertEqual(output['broker_orders_sent'], 0)

    def test_unsupported_and_ood_reports_remain_absent_probabilities(self):
        for values in (None, [None]):
            with self.subTest(values=values):
                report = self.report(values); saved = deepcopy(report)
                previous = self.output(report, legacy=True)
                if values is None:
                    self.consume(previous)
                else:
                    with self.assertRaisesRegex(ContractError, 'LAYA_PRODUCT_PROBABILITIES'):
                        self.consume(previous)
                output = self.output(report)
                self.assertIsNone(output['action_correct_probs'])
                self.consume(output)
                self.assertEqual(report, saved)
                self.assertIs(output['action_head_is_trade_permission'], False)

    def test_malformed_single_row_reports_are_rejected(self):
        malformed = ([], [.9, .1], [True], [math.nan], [math.inf],
                     [-.1], [1.1], ['0.9'], (.9,))
        for values in malformed:
            with self.subTest(values=values):
                with self.assertRaisesRegex(ContractError,
                        'LAYA_SELECTED_ACTION_(SINGLE_ROW_REQUIRED|PROBABILITY)'):
                    self.output(self.report(values))


if __name__ == '__main__':
    unittest.main()
