"""Replay committed raw/calibrated Brier through the typed native NDU bridge.

Only stored training forward receipts are used. No model is loaded, fit, selected
or mutated; this cannot establish held-out quality or realized financial value.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path

from .integrity import ContractError, canonical, digest, read_json_snapshot, sha_file
from .native import NativePorts


def replay(candidate_directory, job_path, native_binary, native_sha256):
    directory = Path(candidate_directory)
    job_path = Path(job_path)
    candidate, original_sha = read_json_snapshot(directory / 'candidate.json')
    if candidate.get('candidate_id') != digest({k: v for k, v in candidate.items()
                                               if k != 'candidate_id'}):
        raise ContractError('CANDIDATE_MANIFEST_HASH')
    if sha_file(directory / 'adapter.safetensors') != candidate['adapter_sha256']:
        raise ContractError('CANDIDATE_ADAPTER_HASH')
    job, job_sha = read_json_snapshot(job_path)
    from . import resident_training_v5 as training_v5
    from . import resident_training_v6 as training_v6
    from . import resident_training_v7 as training_v7
    from . import resident_training_v8 as training_v8
    policies = {module.SCHEMA: module for module in
                (training_v5, training_v6, training_v7, training_v8)}
    policy = policies.get(job.get('objective', {}).get('schema'))
    if (policy is None or job['objective'] != policy.OBJECTIVE
            or candidate.get('price_output_profile') != policy.PRICE_OUTPUT):
        raise ContractError('UNREGISTERED_JOB_UTILITY_OUTPUT_CONTRACT')
    dataset_path = Path(job['dataset'])
    dataset, dataset_sha = read_json_snapshot(dataset_path, 64 * 1024 ** 2)
    if (dataset_sha != job['dataset_sha256']
            or dataset_sha != candidate.get('dataset_file_sha256')
            or digest(dataset) != candidate.get('dataset_id')
            or candidate.get('parent_id') != job.get('parent_id')
            or candidate.get('window') != job.get('window')
            or candidate.get('objective') != job.get('objective')
            or candidate.get('trained_until_ms') != job['window']['training_end_ms']
            or Path(job['output_directory']).resolve() != directory.resolve()):
        raise ContractError('PINNED_JOB_CANDIDATE_CONTEXT_MISMATCH')
    forward = candidate.get('final_price_raw_forward_receipts')
    if not isinstance(forward, list) or not forward:
        raise ContractError('COMMITTED_TRAINING_FORWARD_RECEIPTS_REQUIRED')
    profile = candidate.get('price_calibration', {})
    schema = profile.get('schema')
    if schema == 'heptatrader.laya-price-calibration.v3':
        from . import resident_price_calibration_v3 as calibration
    elif schema == 'heptatrader.laya-price-calibration.v2':
        from . import resident_price_calibration_v2 as calibration
    elif schema == 'heptatrader.laya-price-calibration.v1':
        from . import resident_price_calibration as calibration
    else:
        raise ContractError('UNKNOWN_COMMITTED_PRICE_CALIBRATION')
    if profile.get('output_profile') != policy.PRICE_OUTPUT:
        raise ContractError('JOB_CALIBRATION_VERSION_MISMATCH')
    # Rebuild the complete calibration from the same pinned training dataset,
    # not from a profile that is merely internally self-consistent. This checks
    # labels, causal availability, raw-vector digests, means and coefficients.
    from .dataset import rows_for_training
    from .resident_training_v2 import timed_rows
    from .resident_row_accounting import row_id
    from .resident_price_calibration import verify_candidate_fit
    source_rows, _ = rows_for_training(dataset, job['window'])
    source_rows = timed_rows(source_rows, dataset)
    wanted = set(job['training_row_ids'])
    source_rows = [row for row in source_rows
                   if row['horizon_sec'] == 300 and row_id(row) in wanted]
    profile = verify_candidate_fit(job, candidate, rows=source_rows)
    raw_losses, calibrated_losses, rows, ids = [], [], [], []
    for item in forward:
        probabilities = item.get('raw_probs')
        target = item.get('target_class')
        identity = item.get('training_row_id')
        if (not isinstance(probabilities, list) or len(probabilities) != 7
                or any(type(p) not in (int, float) or not math.isfinite(p)
                       or not 0 <= p <= 1 for p in probabilities)
                or abs(sum(probabilities) - 1) > 1e-5
                or type(target) is not int or not 0 <= target < 7
                or not isinstance(identity, str) or not identity):
            raise ContractError('INVALID_COMMITTED_PRICE_FORWARD')
        ids.append(identity)
        normalized = [float(p) / sum(probabilities) for p in probabilities]
        calibrated = calibration.apply(profile, probabilities)
        raw_losses.append(sum((p - (k == target)) ** 2 for k, p in enumerate(normalized)))
        calibrated_losses.append(sum((p - (k == target)) ** 2 for k, p in enumerate(calibrated)))
        rows.append({'anchor_ms': item.get('anchor_ms'),
                     'outcome_receipt_digest': digest({'candidate_id': candidate['candidate_id'],
                                                       'forward_receipt': item})})
    if (len(set(ids)) != len(ids) or len(ids) != profile['training_rows']
            or digest(sorted(ids)) != profile['training_row_ids_digest']):
        raise ContractError('COMMITTED_TRAINING_POPULATION_MISMATCH')
    native = NativePorts(Path(native_binary), native_sha256)
    native.require_typed_utility()
    binding = candidate['candidate_id']
    raw = native.predictive_utility(raw_losses, rows, candidate['dataset_id'],
        digest(candidate['objective']), output_profile=binding + ':RAW_PRICE_SOFTMAX_F64_RECEIPT_REPLAY')
    calibrated = native.predictive_utility(calibrated_losses, rows, candidate['dataset_id'],
        digest(candidate['objective']), output_profile=binding + ':' + profile['profile_id'] + ':CALIBRATED_F64_RECEIPT_REPLAY')
    if (sha_file(directory / 'candidate.json') != original_sha
            or sha_file(directory / 'adapter.safetensors') != candidate['adapter_sha256']
            or sha_file(job_path) != job_sha or sha_file(dataset_path) != dataset_sha):
        raise ContractError('SOURCE_CHANGED_DURING_REPLAY')
    return {'schema': 'heptatrader.output-utility-audit.v1', 'candidate_id': binding,
            'candidate_manifest_sha256': original_sha, 'adapter_sha256': candidate['adapter_sha256'],
            'job_manifest_sha256': job_sha, 'dataset_file_sha256': dataset_sha,
            'native_binary_sha256': native_sha256, 'training_rows': len(rows),
            'raw_mean_brier_f64': sum(raw_losses) / len(rows),
            'calibrated_mean_brier_f64': sum(calibrated_losses) / len(rows),
            'raw_native_utility': raw, 'calibrated_native_utility': calibrated,
            'source': 'CANDIDATE_COMMITTED_FORWARD_RECEIPTS',
            'pinned_training_source_verified': True, 'calibration_fit_rebuilt': True,
            'model_forward_receipts_independently_reexecuted': False,
            'arithmetic': 'F64_FROM_STORED_F32_PROBABILITIES_THEN_NATIVE_Q32_RECURSION',
            'legacy_receipt_bit_parity_claimed': False, 'training_only': True,
            'independent_new_rows': 0, 'model_forward_calls': 0, 'optimizer_steps': 0,
            'checkpoint_unchanged': True, 'realized_profit_claimed': False,
            'model_adopted': False, 'broker_orders_sent': 0}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--native-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.candidate, args.job, args.native, args.native_sha256)
    with args.output.open('xb') as stream:
        stream.write(canonical(result) + b'\n')
        stream.flush()
        os.fsync(stream.fileno())
    print(json.dumps({k: v for k, v in result.items()
                      if k not in ('raw_native_utility', 'calibrated_native_utility')}))


if __name__ == '__main__':
    main()
