#!/usr/bin/env python3
"""Technical-only replay of exact v1 caches; preserve the original study freeze."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import resource
import sys
import time


def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(x):
    return hashlib.sha256(x).hexdigest()


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path, expected=None):
    raw = Path(path).read_bytes()
    if expected:
        check(sha(raw) == expected, 'FILE_IDENTITY:' + str(path))
    return raw


def exclusive(path, value):
    raw = canonical(value) + b'\n'
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    return sha(raw)


def resources():
    result = {'at_ms': time.time_ns() // 1000000,
              'loadavg': Path('/proc/loadavg').read_text().strip(), 'memory': {}, 'pressure': {}}
    for line in Path('/proc/meminfo').read_text().splitlines():
        name, value = line.split(':', 1)
        if name in ('MemTotal', 'MemAvailable', 'SwapTotal', 'SwapFree'):
            result['memory'][name] = value.strip()
    for name in ('cpu', 'memory', 'io'):
        result['pressure'][name] = (Path('/proc/pressure') / name).read_text().strip()
    return result


def metric(probabilities, logits, labels, indices):
    if not indices:
        return {'rows': 0, 'mean_nll': None, 'mean_brier': None, 'accuracy': None}
    loss, brier, correct = [], [], []
    for i in indices:
        p, y = probabilities[i], labels[i]
        check(len(p) == 7 and all(math.isfinite(v) and v >= 0 for v in p)
              and abs(sum(p) - 1) <= 1e-8, 'PRICE_PROBABILITIES')
        if logits is None:
            check(p[y] > 0, 'ZERO_TRUE_CLASS_PROBABILITY')
            nll = -math.log(p[y])
        else:
            values = logits[i]
            top = max(values)
            nll = top + math.log(sum(math.exp(x - top) for x in values)) - values[y]
        pred = max(range(7), key=lambda j: p[j])
        loss.append(nll)
        brier.append(sum((v - (j == y)) ** 2 for j, v in enumerate(p)))
        correct.append(pred == y)
    return {'rows': len(indices), 'mean_nll': sum(loss) / len(loss),
            'mean_brier': sum(brier) / len(brier), 'correct': sum(correct),
            'accuracy': sum(correct) / len(correct), 'nll_by_row': loss,
            'brier_by_row': brier}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--freeze-sha256', required=True)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--dataset-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--correction', type=Path, required=True)
    parser.add_argument('--correction-sha256', required=True)
    args = parser.parse_args()
    started = time.monotonic()
    cpu_started = time.process_time()
    os.umask(0o077)
    for name in ('CUDA_VISIBLE_DEVICES', 'HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES'):
        check(os.environ.get(name) == '', 'GPU_VISIBILITY_MUST_BE_EXPLICITLY_EMPTY:' + name)
    freeze = json.loads(read(args.root / 'FRESH_EVALUATION_FREEZE.json', args.freeze_sha256))
    check(freeze['status'] == 'FROZEN_BEFORE_LABEL_ACCESS' and freeze['model_fit_allowed'] is False,
          'FROZEN_RESEARCH_CONTRACT')
    correction = json.loads(read(args.correction, args.correction_sha256))
    check(correction['schema'] == 'heptatrader.frozen-sidecar-technical-correction.v1'
          and correction['original_freeze_sha256'] == args.freeze_sha256
          and correction['failed_runner_sha256'] == freeze['runner_sha256']
          and correction['scientific_contract_changed'] is False
          and correction['new_encoder_forwards_allowed'] == 0,
          'TECHNICAL_CORRECTION_CONTRACT')
    check(sha(read(__file__)) == correction['resume_runner_sha256'], 'RESUME_RUNNER_PIN')
    candidate = json.loads(read(correction['candidate_original_path'],
                               freeze['current_original_candidate_sha256']))
    original_profile = candidate['price_calibration']
    check(original_profile == freeze['current_price_calibration'], 'PROFILE_NUMERICAL_VALUES_CHANGED')
    check(original_profile['profile_id'] == sha(canonical({k: v for k, v in original_profile.items()
                                                         if k != 'profile_id'})),
          'ORIGINAL_TYPED_PROFILE_IDENTITY')
    check(canonical(candidate['action_training_profile']) ==
          canonical(freeze['shared_research_action_profile']), 'ACTION_PROFILE_UNCHANGED')
    # The complete candidate byte hash was frozen before label access. Rehydrate
    # exact JSON number types; never recompute or replace the original profile ID.
    freeze = {**freeze, 'current_price_calibration': original_profile}
    cached_root = Path(correction['cache_directory'])
    cached_files = correction['cache_sha256']
    check(set(cached_files) == {p.name for p in cached_root.glob('*.safetensors')},
          'EXACT_ORIGINAL_CACHE_SET')
    for name, expected in cached_files.items():
        check('/' not in name and name.endswith('.safetensors'), 'CACHE_BASENAME')
        read(cached_root / name, expected)
    dataset = json.loads(read(args.dataset, args.dataset_sha256))
    check(dataset['schema'] == 'heptatrader.direct-ib-research-dataset.v1'
          and dataset['source_kind'] == 'DIRECT_IB_RESEARCH'
          and dataset['production_admitted'] is False
          and dataset['protocol_sha256'] == freeze['data_protocol_sha256']
          and dataset['cutoff_ms'] == freeze['evaluation_cutoff_ms'], 'RESEARCH_DATASET_SCOPE')
    rows = dataset['primary_rows']
    check(0 < len(rows) <= 512, 'NO_ELIGIBLE_PRIMARY_ROWS_OR_FIXED_ROW_BOUND')
    args.output.mkdir(mode=0o700, parents=False, exist_ok=False)
    pre = resources()
    exclusive(args.output / 'resource-before.json', pre)
    available_kib = int(pre['memory']['MemAvailable'].split()[0])
    check(available_kib >= freeze['resource']['minimum_memavailable_kib'],
          'RESEARCH_MEMORY_RESERVE_UNAVAILABLE')
    for path, expected in freeze['source_sha256'].items():
        read(path, expected)
    sys.path.insert(0, freeze['learn_directory'])
    import torch
    from safetensors.torch import load_file, save_file
    from laya_cell.model import load_verified_laya
    from laya_cell.resident_model import ResidentDecisionCell
    from laya_cell.dataset import encode_rows
    from laya_cell.resident_training_v2 import action_inference
    from laya_cell import resident_price_calibration

    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    torch.set_float32_matmul_precision('highest')
    torch.use_deterministic_algorithms(True)
    check(not torch.cuda.is_initialized(), 'GPU_ALREADY_INITIALIZED')
    torch.set_grad_enabled(False)
    manifest = json.loads(read(freeze['base_manifest_path'], freeze['base_manifest_sha256']))
    model, tokenizer, base_id = load_verified_laya(Path(freeze['base_directory']), manifest,
                                                 enforce_gpu=False)
    check(base_id == freeze['base_id'], 'BASE_IDENTITY')
    check(all(p.device.type == 'cpu' for p in model.parameters()), 'CPU_ONLY_PARAMETERS')
    check(not torch.cuda.is_initialized(), 'GPU_INITIALIZED_DURING_LOAD')
    cell = ResidentDecisionCell(model, base_id)
    check(cell.profile == freeze['current_model_profile'], 'MODEL_PROFILE')
    initial_state = cell.trainable_state()
    full_states = {}
    for arm in freeze['arms']:
        identity = arm['sha256']
        if identity in full_states:
            continue
        path = args.root / 'weights' / (identity + '.safetensors')
        raw = read(path, identity)
        check(len(raw) == arm['bytes'], 'CANDIDATE_BYTES')
        state = load_file(str(path), device='cpu')
        if arm['arm'] == 'HISTORICAL_PARENT':
            check(set(state) == {k for k in initial_state if '.scorer.' in k}, 'PARENT_SCORER_MASK')
            state = {**initial_state, **state}
        else:
            check(set(state) == set(initial_state), 'COMPLETE_CANDIDATE_MASK')
        full_states[identity] = state
    incumbent = freeze['current_adapter_sha256']
    parent = freeze['parent_adapter_sha256']
    check(incumbent in full_states and parent in full_states, 'REFERENCE_CANDIDATES')
    renderers = freeze['price_renderers']
    cache = {}
    provenance = []
    full_calls = 0
    parity_checks = 0
    max_parity = {'price': 0.0, 'action': 0.0}

    def heads(item):
        values = model.scorer(item['m']).squeeze(-1).float()
        values = values.masked_fill(~item['marker_mask'], -1e4)
        p = torch.softmax(values.detach(), -1)
        k = item['marker_mask'].sum(-1).clamp(min=2).float()
        entropy = -(p * torch.log(p.clamp_min(1e-9))).sum(-1) / torch.log(k)
        top2 = p.topk(2, -1).values
        features = torch.stack([top2[:, 0], top2[:, 0] - top2[:, 1], entropy, k / 255.0], -1)
        action_input = torch.cat([item['pooled'].float(), features], -1).to(model.act_head[0].weight.dtype)
        return values, model.act_head(action_input)

    price_logits = {(renderer, identity): [] for renderer in renderers for identity in full_states}
    action_logits = {identity: [] for identity in full_states}
    native_current_raw_probabilities = []
    used_cache = set()
    check(len(cached_files) == len(rows) * len(renderers), 'CACHE_CARDINALITY')
    for index, row in enumerate(rows):
        check(row['research_source_kind'] == 'DIRECT_IB_RESEARCH' and
              row['production_admitted'] is False and row['horizon_sec'] == 300, 'ROW_SCOPE')
        for renderer_index, renderer in enumerate(renderers):
            cell.restore_trainable(full_states[incumbent])
            batch = encode_rows(tokenizer, [row], max_len=1024, price_input_profile=renderer)
            check(all(t.device.type == 'cpu' for t in batch.values()), 'CPU_ONLY_INPUT')
            cache_name = f'row-{index:04d}-renderer-{renderer_index}.safetensors'
            target = cached_root / cache_name
            check(cache_name in cached_files, 'CACHE_IDENTITY_MISSING')
            # Recheck bytes at use, then verify rendered input equality and the
            # cached current head against saved actual full-forward outputs.
            read(target, cached_files[cache_name])
            saved = load_file(str(target), device='cpu')
            check(set(saved) == {'m', 'pooled', 'current_actual_price', 'current_actual_action'} | set(batch),
                  'CACHE_TENSOR_SET')
            for name, value in batch.items():
                check(torch.equal(value, saved[name]), 'RENDERED_INPUT_UNCHANGED:' + name)
            item = {name: saved[name] for name in ('m', 'pooled', 'marker_mask')}
            check(tuple(item['m'].shape) == (1, 7, 768) and tuple(item['pooled'].shape) == (1, 768),
                  'CACHE_SHAPE')
            actual_price, actual_action = saved['current_actual_price'], saved['current_actual_action']
            used_cache.add(cache_name)
            cached_price, cached_action = heads(item)
            pe = float((actual_price - cached_price).abs().max())
            ae = float((actual_action - cached_action).abs().max())
            max_parity['price'] = max(max_parity['price'], pe)
            max_parity['action'] = max(max_parity['action'], ae)
            check(torch.equal(actual_price, cached_price) and torch.equal(actual_action, cached_action),
                  'CACHE_FULL_FORWARD_PARITY_FAILED')
            parity_checks += 1
            if renderer == freeze['action_input_profile']:
                native_current_raw_probabilities.append(actual_price.softmax(-1)[0].cpu().tolist())
            provenance.append({'sample_id': row['sample_id'], 'renderer': renderer,
                'path': str(target), 'sha256': cached_files[cache_name], 'bytes': target.stat().st_size,
                'token_length': int(batch['input_ids'].shape[-1]),
                'full_forward_parity_exact_in_v1': True, 'saved_full_output_parity_exact_in_v2': True,
                'rendered_input_equality_exact': True})
            for identity, state in full_states.items():
                cell.restore_trainable(state)
                values, actions = heads(item)
                check(torch.isfinite(values).all().item() and torch.isfinite(actions).all().item(),
                      'NONFINITE_MODEL_OUTPUT')
                price_logits[(renderer, identity)].append(values[0].cpu().tolist())
                if renderer == freeze['action_input_profile']:
                    action_logits[identity].append(actions[0].cpu().tolist())
        if index % 10 == 0:
            print(json.dumps({'phase': 'FROZEN_CACHE_EVALUATION', 'rows_completed': index + 1,
                              'rows_total': len(rows), 'full_forward_calls': full_calls}), flush=True)
    check(used_cache == set(cached_files), 'ALL_ORIGINAL_CACHES_REUSED')
    cell.restore_trainable(full_states[incumbent])
    cell.assert_frozen()
    check(not torch.cuda.is_initialized(), 'GPU_INITIALIZED_DURING_EVALUATION')
    labels = [row['target_class'] for row in rows]
    all_indices = list(range(len(rows)))
    disjoint = []
    previous_end = -1
    for i in sorted(all_indices, key=lambda i: (rows[i]['support_interval_ms'][1], rows[i]['anchor_ms'])):
        left, right = rows[i]['support_interval_ms']
        if left > previous_end:
            disjoint.append(i)
            previous_end = right
    cohorts = {'ALL_FIXED_ROWS': all_indices, 'EARLIEST_FINISH_DISJOINT_SUPPORT': disjoint}
    frozen_parent_raw = price_logits[(freeze['action_input_profile'], parent)]
    parent_correct = [max(range(7), key=lambda j: values[j]) == y for values, y in zip(frozen_parent_raw, labels)]
    actions = {}
    for identity, values in action_logits.items():
        profile = None if identity == parent else freeze['shared_research_action_profile']
        if values:
            actions[identity] = action_inference(torch.tensor(values, dtype=torch.float32), profile)
        else:
            actions[identity] = {'recommendations': [], 'action_correct_probs': [], 'status': 'NO_ROWS'}
    result_arms = []
    for arm in freeze['arms']:
        values = price_logits[(arm['renderer'], arm['sha256'])]
        probabilities = torch.softmax(torch.tensor(values, dtype=torch.float64), -1).tolist() if values else []
        action = actions[arm['sha256']]
        costs = [3.0 * (not correct) if signal == 'RESEARCH_ONLY_ACT_CANDIDATE' else 0.5
                 for signal, correct in zip(action['recommendations'], parent_correct)]
        results = {}
        for name, indices in cohorts.items():
            results[name] = {**metric(probabilities, values, labels, indices),
                'mean_parent_raw_answer_action_cost': sum(costs[i] for i in indices) / len(indices) if indices else None,
                'action_counts': dict(Counter(action['recommendations'][i] for i in indices))}
        result_arms.append({**arm, 'metrics': results, 'price_logits': values,
            'raw_price_probabilities_f64': probabilities, 'action': action,
            'action_logits_raw_input': action_logits[arm['sha256']],
            'action_cost_by_row': costs, 'all_profiles_explicit_research_only': True})
    prior = [freeze['existing_train_prior']] * len(rows)
    calibrated = [resident_price_calibration.apply(freeze['current_price_calibration'], p)
                  for p in native_current_raw_probabilities]
    baselines = {}
    for name, probabilities in [('EXISTING_TRAIN_LAPLACE_PRIOR', prior),
                                ('CURRENT_REAL_V3_CALIBRATED_RAW_PRICE', calibrated)]:
        baselines[name] = {cohort: metric(probabilities, None, labels, indices)
                           for cohort, indices in cohorts.items()}
    baselines['ALWAYS_ESCALATE'] = {name: {'rows': len(indices),
        'mean_parent_raw_answer_action_cost': 0.5 if indices else None}
        for name, indices in cohorts.items()}
    runtime = {'python': sys.version, 'torch': torch.__version__,
        'torch_configuration': torch.__config__.show(),
        'versions': {name: importlib.metadata.version(name) for name in
                     ('transformers', 'safetensors', 'tokenizers', 'numpy')},
        'cpu_only': True, 'gpu_initialized': torch.cuda.is_initialized(),
        'torch_intraop_threads': torch.get_num_threads(),
        'torch_interop_threads': torch.get_num_interop_threads(),
        'max_rss_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
        'self_cpu_seconds': time.process_time() - cpu_started, 'wall_seconds': time.monotonic() - started}
    result = {'schema': 'heptatrader.frozen-fresh-cpu-sidecar-result.v2',
        'status': 'COMPLETE_FIXED_RESEARCH_EVALUATION', 'freeze_sha256': args.freeze_sha256,
        'dataset_sha256': args.dataset_sha256, 'base_id': base_id, 'rows': len(rows),
        'technical_correction_sha256': args.correction_sha256,
        'original_failed_job_id': correction['failed_job_id'],
        'original_full_forward_calls': len(cached_files), 'cached_forwards_reused': len(used_cache),
        'original_freeze_modified': False,
        'class_counts': dict(Counter(labels)), 'cohort_indices': cohorts,
        'sample_ids': [row['sample_id'] for row in rows], 'parent_raw_correct': parent_correct,
        'arms': result_arms, 'baselines': baselines, 'feature_artifacts': provenance,
        'full_forward_calls': full_calls, 'full_vs_cache_parity_checks': parity_checks,
        'max_parity_error': max_parity, 'runtime': runtime,
        'complete_original_base_unchanged': True, 'incumbent_restored_in_memory': True,
        'new_gradients': 0, 'new_optimizer_steps': 0, 'original_files_modified': False,
        'production_adopted': False, 'broker_order_operations': 0,
        'financial_profit_measured': False, 'statistical_independence_proven': False,
        'shared_encoder_cost_accounted_once': True}
    identity = exclusive(args.output / 'RESULT.private.json', result)
    exclusive(args.output / 'resource-after.json', resources())
    print(json.dumps({'phase': 'COMPLETE', 'result_sha256': identity,
        'rows': len(rows), 'disjoint_support_rows': len(disjoint),
        'full_forward_calls': full_calls, 'parity_checks': parity_checks,
        'wall_seconds': runtime['wall_seconds'], 'max_rss_bytes': runtime['max_rss_bytes']}), flush=True)


if __name__ == '__main__':
    main()
