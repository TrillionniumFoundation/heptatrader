"""Replay binds one immutable candidate, job, dataset and fitted transform."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from laya_cell import resident_price_baselines as baselines
from laya_cell import resident_price_calibration as v1
from laya_cell import resident_price_calibration_v2 as v2
from laya_cell import resident_price_calibration_v3 as v3
from laya_cell import resident_price_input as inputs
from laya_cell import resident_training_v5 as training_v5
from laya_cell import resident_training_v6 as training_v6
from laya_cell import resident_training_v7 as training_v7
from laya_cell import resident_training_v8 as training_v8
from laya_cell import utility_audit
from laya_cell.integrity import ContractError, canonical, digest, read_json_snapshot, sha_file
from laya_cell.resident_row_accounting import row_id
from laya_cell.tests.test_resident_price_calibration import real_dataset_population
from laya_cell.utility_measurement import brier_request


class UtilityAuditTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / 'candidate'
        self.directory.mkdir()
        (self.directory / 'adapter.safetensors').write_bytes(b'unit-test-artifact-not-a-model')
        self.dataset, self.window, self.rows = real_dataset_population()
        self.data_path = self.root / 'dataset.json'
        self.data_path.write_bytes(canonical(self.dataset) + b'\n')
        self.job = {'dataset': str(self.data_path), 'dataset_sha256': sha_file(self.data_path),
                    'parent_id': 'a' * 64, 'window': self.window,
                    'objective': {'schema': inputs.V8_OBJECTIVE_SCHEMA},
                    'output_directory': str(self.directory),
                    'training_row_ids': [row_id(row) for row in self.rows]}
        self.job_path = self.root / 'job.json'
        self.job_path.write_bytes(canonical(self.job) + b'\n')
        self.raw = [[.6, .1, .05, .05, .07, .08, .05] for _ in self.rows]
        self.build_candidate(v3)

    def build_candidate(self, policy, training=None):
        training = training or {v1: training_v5, v2: training_v6, v3: training_v8}[policy]
        self.job['objective'] = deepcopy(training.OBJECTIVE)
        self.job_path.write_bytes(canonical(self.job) + b'\n')
        input_profile = inputs.COMPACT if training is training_v7 else inputs.RAW
        binding = (inputs.bindings({}, objective_schema=training.SCHEMA)
                   if training in (training_v7, training_v8) else {})
        reference = baselines.freeze(self.rows, self.window['training_end_ms'])
        profile = policy.fit(self.rows, self.raw, cutoff_ms=self.window['training_end_ms'],
            parent_id=self.job['parent_id'], adapter_sha256=sha_file(self.directory / 'adapter.safetensors'),
            price_baselines=reference)
        self.candidate = {'parent_id': self.job['parent_id'], 'window': self.window,
            'objective': self.job['objective'], 'trained_until_ms': self.window['training_end_ms'],
            'dataset_id': digest(self.dataset), 'dataset_file_sha256': sha_file(self.data_path),
            'adapter_sha256': profile['adapter_sha256'], 'price_baselines': reference,
            'price_output_profile': policy.OUTPUT, 'price_calibration': profile,
            'price_calibration_training_measurement': policy.training_measurement(profile, self.raw, self.rows),
            **binding,
            'final_price_raw_forward_receipts': [
                {'training_row_id': row_id(row), 'raw_probs': raw,
                 **{key: row[key] for key in ('target_class', 'anchor_ms', 'outcome_available_at_ms')},
                 'price_input_profile': input_profile,
                 'price_input_id': digest(inputs.model_state(row['state'], input_profile))}
                for row, raw in zip(self.rows, self.raw)]}
        self.write_candidate()

    def write_candidate(self):
        self.candidate['candidate_id'] = digest({k: v for k, v in self.candidate.items()
                                                if k != 'candidate_id'})
        (self.directory / 'candidate.json').write_bytes(canonical(self.candidate) + b'\n')

    def run_audit(self):
        # Arithmetic in this unit suite is deliberately not a native substitute.
        # Native unit/recursion behavior is tested by the actual Rust bridge.
        def measurement(losses, rows, dataset, objective, *, output_profile):
            request, values = brier_request(losses, rows, dataset, objective,
                                            output_profile=output_profile)
            return {'measurement_digest': request['measurement_digest'],
                    'measurement': values}
        with patch.object(utility_audit, 'NativePorts') as native:
            native.return_value.predictive_utility.side_effect = measurement
            result = utility_audit.replay(self.directory, self.job_path, '/not-executed', 'b' * 64)
            native.return_value.require_typed_utility.assert_called_once()
            return result

    def test_all_supported_historical_calibrations_rebuild_from_the_pinned_dataset(self):
        for policy, training in ((v1, training_v5), (v2, training_v6),
                                 (v2, training_v7), (v3, training_v8)):
            with self.subTest(schema=training.SCHEMA):
                self.build_candidate(policy, training)
                result = self.run_audit()
                self.assertTrue(result['pinned_training_source_verified'])
                self.assertTrue(result['calibration_fit_rebuilt'])
                self.assertFalse(result['model_forward_receipts_independently_reexecuted'])
                self.assertEqual(result['training_rows'], 32)
                self.assertNotEqual(result['raw_native_utility']['measurement_digest'],
                                    result['calibrated_native_utility']['measurement_digest'])

    def test_v8_cannot_downgrade_to_a_self_consistent_v2_transform(self):
        self.build_candidate(v2, training_v8)
        with self.assertRaisesRegex(ContractError, 'UNREGISTERED_JOB_UTILITY_OUTPUT_CONTRACT'):
            self.run_audit()

    def test_matching_candidate_and_job_cannot_redefine_the_registered_objective(self):
        self.job['objective']['max_steps'] = 999
        self.job_path.write_bytes(canonical(self.job) + b'\n')
        self.candidate['objective'] = self.job['objective']
        self.write_candidate()
        with self.assertRaisesRegex(ContractError, 'UNREGISTERED_JOB_UTILITY_OUTPUT_CONTRACT'):
            self.run_audit()

    def test_rehashed_candidate_cannot_reuse_calibration_for_different_raw_vectors(self):
        self.candidate['final_price_raw_forward_receipts'][0]['raw_probs'] = [1 / 7] * 7
        self.write_candidate()
        with self.assertRaisesRegex(ContractError, 'FIT_REPLAY_CHANGED'):
            self.run_audit()

    def test_label_availability_and_input_identity_are_checked_against_original_rows(self):
        original = deepcopy(self.candidate)
        for key, value in [('target_class', 0), ('anchor_ms', 0),
                           ('outcome_available_at_ms', self.window['training_end_ms'] + 1),
                           ('price_input_id', 'f' * 64)]:
            self.candidate = deepcopy(original)
            self.candidate['final_price_raw_forward_receipts'][0][key] = value
            self.write_candidate()
            with self.subTest(key=key), self.assertRaises(ContractError):
                self.run_audit()

    def test_self_consistent_foreign_profile_cannot_change_parent_or_output_contract(self):
        original = deepcopy(self.candidate)
        for key, value in [('parent_id', 'e' * 64), ('price_output_profile', v2.OUTPUT)]:
            self.candidate = deepcopy(original)
            self.candidate[key] = value
            self.write_candidate()
            with self.subTest(key=key), self.assertRaises(ContractError):
                self.run_audit()

    def test_same_adapter_manifest_replacement_after_snapshot_is_detected(self):
        original = read_json_snapshot
        def replace_after_read(path, maximum=1024 ** 2):
            result = original(path, maximum)
            if Path(path) == self.directory / 'candidate.json':
                self.candidate['revision_note'] = 'different-same-adapter-manifest'
                self.write_candidate()
            return result
        with patch.object(utility_audit, 'read_json_snapshot', side_effect=replace_after_read), \
                self.assertRaisesRegex(ContractError, 'SOURCE_CHANGED_DURING_REPLAY'):
            self.run_audit()

    def test_changed_dataset_is_rejected_before_native_call(self):
        self.data_path.write_bytes(canonical({**self.dataset, 'changed': True}) + b'\n')
        with patch.object(utility_audit, 'NativePorts') as native, \
                self.assertRaisesRegex(ContractError, 'PINNED_JOB_CANDIDATE_CONTEXT_MISMATCH'):
            utility_audit.replay(self.directory, self.job_path, '/not-executed', 'b' * 64)
        native.assert_not_called()


if __name__ == '__main__':
    unittest.main()
