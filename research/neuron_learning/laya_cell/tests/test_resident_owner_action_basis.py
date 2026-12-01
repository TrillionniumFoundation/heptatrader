"""Manufactured target-identity controls; no inference, tensor, or profile fit."""
import ast
from copy import deepcopy
import inspect
from types import SimpleNamespace
import unittest

from laya_cell import resident_owner as owner
from laya_cell import resident_owner_predict as predictor
from laya_cell.integrity import ContractError


class ActionCorrectnessBasisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        function = ast.parse(inspect.getsource(predictor.predict_payload)).body[0]
        result = function.body[-1]
        assert isinstance(result, ast.Return) and isinstance(result.value, ast.Dict)
        cls.expression = compile(ast.Expression(result.value), '<callback-output>', 'eval')

    def setUp(self):
        self.candidate = {
            'candidate_id': 'c' * 64, 'parent_id': 'a' * 64, 'base_id': 'b' * 64,
            'objective': {'action_target': owner.ACTION_PARENT_TARGET},
            'action_output_profile': 'MANUFACTURED_ACTION_PROFILE',
            'price_output_profile': 'MANUFACTURED_PRICE_PROFILE',
            'closed_action_source_id': 'd' * 64, 'closed_action_source_sha256': 'e' * 64,
            'action_training_profile': {'profile_id': 'f' * 64, 'action_optimizer_admitted': True},
            'trained_until_ms': 900, 'created_at_ms': 800,
        }
        self.request = {'request_id': 'manufactured-basis', 'expires_at_ms': 10000}

    def output(self, values=(.25,), candidate=None):
        c = self.candidate if candidate is None else candidate
        context = {'candidate': c, 'base_id': c['base_id'], 'request': self.request,
            'row': {'state': {'manufactured': True}}, 'sample': {'anchor_ms': 1000, 'sample_id': 'a' * 64},
            'prefixes': [], 'source': {'manufactured': True}, 'prices': [1.] + [0.] * 6,
            'raw': [0., 1.] + [0.] * 5, 'action': {'action_correct_probs': None if values is None else list(values)},
            'time': SimpleNamespace(time=lambda: 2.)}
        return eval(self.expression, predictor.__dict__, context)

    def consume(self, output, candidate=None):
        owner._output(output, self.request,
                      {'candidate': self.candidate if candidate is None else candidate}, 2001)

    def test_actual_return_expression_preserves_parent_event_and_child_price(self):
        saved = deepcopy(self.candidate)
        output = self.output()
        self.consume(output)
        basis = output['action_correctness_basis']
        self.assertEqual(output['schema'], owner.SELECTED_OUTPUT_SCHEMA)
        self.assertEqual(basis['parent_candidate_id'], 'a' * 64)
        self.assertEqual(basis['feature_candidate_id'], 'c' * 64)
        self.assertEqual(basis['correctness_target'], owner.ACTION_PARENT_TARGET)
        self.assertEqual(basis['answer_basis'], 'FIRST_MAX_OF_SAVED_PARENT_PRICE7_EQUALS_OBSERVED_CLASS')
        self.assertEqual(basis['classes'], ['PARENT_CORRECT', 'PARENT_WRONG'])
        self.assertEqual(output['price_probs'], [1.] + [0.] * 6)
        self.assertEqual(output['raw_price_probs'], [0., 1.] + [0.] * 5)
        self.assertEqual(output['action_correct_probs'], [.25, .75])
        self.assertEqual(self.candidate, saved)
        for name in ('corresponds_to_returned_child_answer', 'natural_population_probability_calibrated',
                     'execution_success_probability', 'model_or_trade_permission'):
            self.assertIs(basis[name], False)
        self.assertIs(output['action_head_is_trade_permission'], False)
        self.assertEqual(output['broker_orders_sent'], 0)

    def test_wrong_identity_or_claim_is_rejected_before_release(self):
        changes = {
            'parent_candidate_id': 'c' * 64, 'feature_candidate_id': 'a' * 64,
            'closed_action_source_id': '0' * 64, 'closed_action_source_sha256': '0' * 64,
            'action_training_profile_id': '0' * 64, 'action_optimizer_admitted': False,
            'correctness_target': 'CHILD_CALIBRATED_ANSWER_CORRECTNESS',
            'returned_price_output_profile': 'OTHER_PROFILE',
            'classes': ['PARENT_WRONG', 'PARENT_CORRECT'],
            'corresponds_to_returned_child_answer': True,
            'natural_population_probability_calibrated': True,
            'model_or_trade_permission': True,
            # Python False == 0 must not weaken the typed output contract.
            'execution_success_probability': 0,
        }
        for key, value in changes.items():
            with self.subTest(field=key):
                output = self.output()
                output['action_correctness_basis'][key] = value
                with self.assertRaisesRegex(ContractError, 'LAYA_PRODUCT_ACTION_CORRECTNESS_BINDING'):
                    self.consume(output)

    def test_missing_extra_or_legacy_context_is_rejected(self):
        for mode in ('missing', 'extra', 'legacy'):
            with self.subTest(mode=mode):
                output = self.output()
                if mode == 'missing':
                    del output['action_correctness_basis']
                elif mode == 'extra':
                    output['action_correctness_basis']['invented_verified_claim'] = True
                else:
                    output['schema'] = 'heptatrader.laya-selected-price-output.v1'
                with self.assertRaises(ContractError):
                    self.consume(output)

    def test_none_and_ood_keep_context_without_inventing_probabilities(self):
        for values in (None, (None,)):
            with self.subTest(values=values):
                output = self.output(values)
                self.consume(output)
                self.assertIsNone(output['action_correct_probs'])
                self.assertEqual(output['action_correctness_basis'], owner.action_correctness_basis(self.candidate))

    def test_absent_source_and_profile_links_are_explicit_not_fabricated(self):
        candidate = deepcopy(self.candidate)
        candidate.pop('closed_action_source_id')
        candidate.pop('closed_action_source_sha256')
        candidate['action_training_profile'] = None
        output = self.output(None, candidate)
        self.consume(output, candidate)
        for key in ('closed_action_source_id', 'closed_action_source_sha256', 'action_training_profile_id'):
            self.assertIsNone(output['action_correctness_basis'][key])
        self.assertIsNone(output['action_correct_probs'])

    def test_unsupported_profile_cannot_release_nonmissing_probability(self):
        for profile in (None, {'profile_id': 'f' * 64, 'action_optimizer_admitted': False}):
            with self.subTest(profile=profile):
                candidate = deepcopy(self.candidate); candidate['action_training_profile'] = profile
                output = self.output((.25,), candidate)
                with self.assertRaisesRegex(ContractError, 'LAYA_PRODUCT_UNSUPPORTED_ACTION_PROBABILITY'):
                    self.consume(output, candidate)
                output = self.output(None, candidate)
                self.consume(output, candidate)
                self.assertIsNone(output['action_correct_probs'])
                self.assertIs(output['action_correctness_basis']['action_optimizer_admitted'], False)

    def test_malformed_target_binding_is_rejected(self):
        changes = (
            ('parent_id', 'not-a-digest'),
            ('candidate_id', 'not-a-digest'),
            ('objective', {'action_target': 'CHILD_CORRECTNESS'}),
            ('closed_action_source_id', None),
            ('action_training_profile', {'profile_id': 'not-a-digest'}),
            ('price_output_profile', ''),
        )
        for key, value in changes:
            with self.subTest(field=key):
                candidate = deepcopy(self.candidate); candidate[key] = value
                with self.assertRaisesRegex(ContractError, 'LAYA_ACTION_CORRECTNESS_'):
                    owner.action_correctness_basis(candidate)


if __name__ == '__main__':
    unittest.main()
