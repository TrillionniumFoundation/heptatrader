"""Prediction-loss units, chronology and exact output binding without model loads."""
import copy
import math
import unittest

from laya_cell.integrity import ContractError, digest
from laya_cell.native import NativePorts
from laya_cell.utility_measurement import BRIER_PROFILE, brier_request


class UtilityMeasurementTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(anchor_ms=1000, outcome_receipt_digest='a' * 64),
                     dict(anchor_ms=3_601_000, outcome_receipt_digest='b' * 64)]

    def request(self, losses=(0.5, 1.0), rows=None, **kwargs):
        return brier_request(list(losses), rows or self.rows, 'c' * 64, 'd' * 64, **kwargs)

    def test_time_weighted_mean_has_explicit_dimensionless_units(self):
        request, measurement = self.request()
        self.assertEqual(request['op'], 'typed_utility')
        self.assertEqual(request['utility_profile'], BRIER_PROFILE)
        self.assertEqual(request['measurement_digest'], digest(measurement))
        events = request['events']
        self.assertEqual(events[0]['instant'], -0.25)
        self.assertAlmostEqual(events[0]['discount'], math.exp(-1))
        self.assertEqual(events[1]['instant'], -0.5)
        self.assertFalse(measurement['realized_profit_claimed'])

    def test_balanced_training_order_does_not_reverse_physical_time(self):
        forward = self.request()
        reverse = self.request((1.0, 0.5), list(reversed(self.rows)))
        self.assertEqual(forward, reverse)

    def test_raw_and_calibrated_outputs_cannot_share_measurement_identity(self):
        raw, _ = self.request()
        calibrated, _ = self.request(output_profile='CENTERED_BRIER_V3:' + 'e' * 64)
        self.assertEqual(raw['events'], calibrated['events'])
        self.assertNotEqual(raw['measurement_digest'], calibrated['measurement_digest'])

    def test_rejects_nonfinite_positive_reward_and_duplicate_observation(self):
        for invalid in (float('nan'), float('inf'), -0.01, 2.01, True):
            with self.subTest(loss=invalid), self.assertRaises(ContractError):
                self.request((invalid, 1.0))
        with self.assertRaisesRegex(ContractError, 'DUPLICATE'):
            self.request(rows=[self.rows[0], self.rows[0]])
        with self.assertRaisesRegex(ContractError, 'DUPLICATE'):
            self.request(rows=[self.rows[0], {**self.rows[0], 'anchor_ms': 2000}])

    def test_rejects_missing_source_time_and_zero_outcome_identity(self):
        for field, value in [('anchor_ms', True), ('anchor_ms', -1),
                             ('outcome_receipt_digest', '0' * 64)]:
            rows = copy.deepcopy(self.rows)
            rows[0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ContractError):
                self.request(rows=rows)

    def test_native_wrapper_checks_exact_semantic_echo(self):
        ports = object.__new__(NativePorts)
        ports.call = lambda request: {'utility_profile': request['utility_profile'],
                                      'measurement_digest': request['measurement_digest']}
        result = ports.predictive_utility([0.5, 1.0], self.rows, 'c' * 64, 'd' * 64)
        self.assertEqual(digest(result['measurement']), result['measurement_digest'])
        ports.call = lambda request: {'utility_profile': BRIER_PROFILE,
                                      'measurement_digest': '0' * 64}
        with self.assertRaisesRegex(ContractError, 'BINDING_MISMATCH'):
            ports.predictive_utility([0.5, 1.0], self.rows, 'c' * 64, 'd' * 64)

    def test_old_binary_rejected_by_preflight_before_any_measurement(self):
        ports = object.__new__(NativePorts)
        seen = []
        def old_call(request):
            seen.append(request)
            raise ContractError('NATIVE_REJECTED:UNKNOWN_OPERATION')
        ports.call = old_call
        with self.assertRaisesRegex(ContractError, 'REQUIRED_BEFORE_TRAINING'):
            ports.require_typed_utility()
        self.assertEqual(seen, [{'op': 'utility_capabilities'}])
        ports.call = lambda request: {'utility_protocol': 'heptatrader.typed-utility.v1',
            'utility_profiles': [BRIER_PROFILE, 'MEAN_REALIZED_NET_USD_DIV100_V1']}
        ports.require_typed_utility()


if __name__ == '__main__':
    unittest.main()
