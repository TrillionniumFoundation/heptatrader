#!/usr/bin/env python3
"""Independent NumPy64 audit of frozen head inputs, never a Torch resume.

The original remote cache-resume dispatch remains unresolved. This executable
does not dispatch there, load an encoder, fit a parameter, or change the freeze.
Saved incumbent full-forward logits remain separately identifiable observations.
"""
from __future__ import annotations
import argparse
import ast
import base64
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import resource
import struct
import time

import numpy as np
import scipy
from scipy.special import ndtr


def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, expected=None):
    raw = Path(path).read_bytes()
    if expected is not None:
        assert sha(raw) == expected, ('FILE_IDENTITY', str(path))
    return raw


def tensors(path, expected):
    raw = read(path, expected)
    assert len(raw) >= 8
    n = struct.unpack('<Q', raw[:8])[0]
    assert 0 < n <= 65536 and 8 + n <= len(raw)
    header, body = json.loads(raw[8:8+n]), raw[8+n:]
    result, regions = {}, []
    for name, spec in header.items():
        if name == '__metadata__':
            continue
        dtype = {'F32': '<f4', 'F16': '<f2', 'BOOL': '?', 'I64': '<i8'}[spec['dtype']]
        left, right = spec['data_offsets']
        assert 0 <= left <= right <= len(body)
        size = math.prod(spec['shape']) * np.dtype(dtype).itemsize
        assert right - left == size
        regions.append((left, right))
        result[name] = np.frombuffer(body[left:right], dtype).reshape(spec['shape']).copy()
        assert np.isfinite(result[name]).all()
    regions.sort()
    assert regions[0][0] == 0 and regions[-1][1] == len(body)
    assert all(a[1] == b[0] for a, b in zip(regions, regions[1:]))
    return result


def selected_defs(path, expected, names, namespace):
    tree = ast.parse(read(path, expected), str(path))
    found, chosen = set(), []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            keys = {node.name}
        elif isinstance(node, ast.Assign):
            keys = {n.id for n in node.targets if isinstance(n, ast.Name)}
        else:
            continue
        if keys & names:
            assert keys <= names
            found |= keys
            chosen.append(node)
    assert found == names, (str(path), names-found)
    exec(compile(ast.Module(body=chosen, type_ignores=[]), str(path), 'exec'), namespace)
    return namespace


def softmax(values):
    values = np.asarray(values, dtype=np.float64)
    z = np.exp(values-values.max(axis=-1, keepdims=True))
    return z/z.sum(axis=-1, keepdims=True)


def metric(probabilities, logits, labels, indices):
    if not indices:
        return dict(rows=0, mean_nll=None, mean_brier=None, accuracy=None)
    losses, briers, hits = [], [], []
    for i in indices:
        p, y = probabilities[i], labels[i]
        assert len(p) == 7 and np.isfinite(p).all() and np.min(p) >= 0
        assert abs(sum(p)-1) <= 1e-8
        if logits is None:
            nll = -math.log(p[y])
        else:
            v = logits[i]
            top = max(v)
            nll = top+math.log(sum(math.exp(x-top) for x in v))-v[y]
        losses.append(float(nll))
        briers.append(float(sum((v-(j == y))**2 for j, v in enumerate(p))))
        hits.append(int(np.argmax(p)) == y)
    return dict(rows=len(indices), mean_nll=sum(losses)/len(losses),
                mean_brier=sum(briers)/len(briers), correct=sum(hits),
                accuracy=sum(hits)/len(hits), nll_by_row=losses, brier_by_row=briers)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--archived', type=Path, required=True)
    ap.add_argument('--act-root', type=Path, required=True)
    ap.add_argument('--source', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    os.umask(0o077)
    started, cpu_started = time.monotonic(), time.process_time()
    root = args.root
    freeze_sha = '03f9ce4cddd2eec57859089af9a042c046fd8387bd377a2a4a6a50623fed39e6'
    data_sha = '9a00141465778f67190d5dde5d6b8409d4366db338f66c47524b3b983a442634'
    freeze = json.loads(read(root/'FRESH_EVALUATION_FREEZE.private.json', freeze_sha))
    correction = json.loads(read(root/'TECHNICAL_CORRECTION.json',
        '7eb393248f2e896d7bc9e70ba9d8c5b44bf14681ce5dd59b9b5b78bc1b24c243'))
    candidate = json.loads(read(root/'CURRENT_CANDIDATE_ORIGINAL.private.json',
                               freeze['current_original_candidate_sha256']))
    data = json.loads(read(root/'research-dataset.json', data_sha))
    assert data['production_admitted'] is False and data['source_kind'] == 'DIRECT_IB_RESEARCH'
    assert data['cutoff_ms'] == freeze['evaluation_cutoff_ms']
    rows, renderer_names = data['primary_rows'], freeze['price_renderers']
    assert len(rows) == 17 and len(renderer_names) == 2
    assert candidate['price_calibration'] == freeze['current_price_calibration']
    assert canonical(candidate['action_training_profile']) == canonical(freeze['shared_research_action_profile'])

    # Execute the unchanged pure validation/apply definitions. Their source
    # contains no imported Torch path and its complete-file SHA is fixed.
    class ContractError(Exception):
        pass
    common = {'math': math, 're': re, 'ContractError': ContractError,
              'digest': lambda value: sha(canonical(value))}
    accounting = selected_defs(args.source/'resident_row_accounting.py',
        '4cc0bd78fcc8990e1ba61be7eb1b206fe0e7dcc2283ffa84a444c3199005cea5',
        {'BATCH_SIZE', 'MAX_STEPS', 'MAX_TRAINING_ROWS', 'MIN_TRAINING_ROWS'}, {})
    price_ns = selected_defs(args.source/'resident_price_calibration_v3.py',
        '623e2e871644d6f68efaba91e331150da0a453b557155aec4665b21b28dd0a96',
        {'SCHEMA', 'OUTPUT', 'CHILD_SCOPE', 'PARENT_SCOPE', 'SPEC', 'PARENT_SPEC', '_SHA',
         '_need', '_probabilities', '_maximum_weight', 'validate', 'apply'},
        {**common, **accounting})
    action_ns = selected_defs(args.source/'resident_action_v2_research.py',
        '57107c7d5ba3eb72dd20ca7985a454f7c70b9c57dcfe417454fa49396edd5674',
        {'SCHEMA', 'MIN_TRAIN_ROWS', 'MIN_EACH_LABEL', 'MAX_TRAIN_ROWS',
         'MAX_TRAIN_TEMPERATURE', 'PAIRED_BATCH_BALANCE', '_check_profile',
         'research_action_recommendation'}, dict(common))
    price_profile = price_ns['validate'](candidate['price_calibration'])
    action_profile = action_ns['_check_profile'](candidate['action_training_profile'])
    temperature = action_profile['action_temperature_training_only']

    selected = json.loads(read(args.archived/'selected_base_tensors.private.json'))
    base = {}
    source_identity = {}
    for name in ('scorer.0.weight', 'scorer.0.bias', 'scorer.1.bias'):
        v = selected['selected'][name]
        b = base64.b64decode(v['data_base64'], validate=True)
        assert sha(b) == v['sha256'] and v['dtype'] == 'F16'
        base[name] = np.frombuffer(b, '<f2').astype(np.float64).reshape(v['shape'])
        source_identity[name] = dict(sha256=sha(b), bytes=len(b))
    b = read(args.archived/'audit/originals/SCORER_BASE.bin',
             'f4d03f3d03dd5e8e96864649ec48a8483fe5fdd89f5542f98d7d47a6d0fbe672')
    base['scorer.1.weight'] = np.frombuffer(b[:1179648], '<f2').astype(np.float64).reshape(768, 768)
    base['scorer.3.bias'] = np.frombuffer(b[1179648:1179650], '<f2').astype(np.float64)
    base['scorer.3.weight'] = np.frombuffer(b[1179650:], '<f2').astype(np.float64).reshape(1, 768)
    source_identity['SCORER_BASE.bin'] = dict(sha256=sha(b), bytes=len(b))
    act_manifest = json.loads(read(args.act_root/'weights/MANIFEST.private.json'))
    for name, v in act_manifest['tensors'].items():
        b = read(args.act_root/'weights'/v['file'], v['sha256'])
        base[name] = np.frombuffer(b, '<f2').astype(np.float64).reshape(v['shape'])
        source_identity[name] = dict(sha256=sha(b), bytes=len(b))

    states = {}
    for arm in freeze['arms']:
        key = arm['sha256']
        if key in states:
            continue
        path = root/'weights'/(key+'.safetensors')
        assert path.stat().st_size == arm['bytes']
        states[key] = {k: v.astype(np.float64) for k, v in tensors(path, key).items()}
    current, parent = freeze['current_adapter_sha256'], freeze['parent_adapter_sha256']
    assert len(states) == 10 and current in states and parent in states
    assert set(correction['cache_sha256']) == {p.name for p in (root/'features').glob('*.safetensors')}
    caches, cache_pins = {}, []
    for i, row in enumerate(rows):
        for j, renderer in enumerate(renderer_names):
            name = f'row-{i:04d}-renderer-{j}.safetensors'
            f = tensors(root/'features'/name, correction['cache_sha256'][name])
            assert f['m'].shape == (1, 7, 768) and f['pooled'].shape == (1, 768)
            assert f['marker_mask'].shape == (1, 7) and f['marker_mask'].all()
            caches[(i, renderer)] = f
            cache_pins.append(dict(name=name, sha256=correction['cache_sha256'][name], sample_id=row['sample_id']))

    def head(item, adapter):
        m = item['m'].astype(np.float64)
        x = (m-m.mean(-1, keepdims=True))/np.sqrt(m.var(-1, keepdims=True)+1e-5)
        x = x*base['scorer.0.weight']+base['scorer.0.bias']
        z = x@base['scorer.1.weight'].T+base['scorer.1.bias']
        # Follow nested LoRA operations; do not substitute a rounded merged W.
        z[..., :4] += (x@adapter['model.scorer.1.A'].T)@adapter['model.scorer.1.B'].T
        g = z*ndtr(z)
        score = g@base['scorer.3.weight'].T+base['scorer.3.bias']
        score += (g@adapter['model.scorer.3.A'].T)@adapter['model.scorer.3.B'].T
        score = score[..., 0]
        p = softmax(score)
        top = np.sort(p, axis=-1)[..., -2:]
        k = item['marker_mask'].sum(-1).clip(2).astype(np.float64)
        entropy = -(p*np.log(p.clip(1e-9))).sum(-1)/np.log(k)
        features = np.stack([top[..., -1], top[..., -1]-top[..., -2], entropy, k/255], -1)
        act_input = np.concatenate([item['pooled'].astype(np.float64), features], -1)
        a = act_input@base['act_head.0.weight'].T+base['act_head.0.bias']
        h = a*ndtr(a)
        act = h@base['act_head.2.weight'].T+base['act_head.2.bias']
        if 'model.act_head.2.A' in adapter:
            act += (h[..., :64]@adapter['model.act_head.2.A'].T)@adapter['model.act_head.2.B'].T
        return score[0], act[0]

    scores, acts, saved_scores, saved_acts = {}, {}, {}, {}
    for renderer in renderer_names:
        saved_scores[renderer] = np.array([caches[(i, renderer)]['current_actual_price'][0] for i in range(len(rows))], dtype=np.float64)
        saved_acts[renderer] = np.array([caches[(i, renderer)]['current_actual_action'][0] for i in range(len(rows))], dtype=np.float64)
        for identity, state in states.items():
            predicted = [head(caches[(i, renderer)], state) for i in range(len(rows))]
            scores[(renderer, identity)] = np.array([p[0] for p in predicted])
            acts[(renderer, identity)] = np.array([p[1] for p in predicted])

    labels = [row['target_class'] for row in rows]
    raw = freeze['action_input_profile']
    parent_correct = scores[(raw, parent)].argmax(-1) == labels
    cohorts = {'ALL_FIXED_ROWS': list(range(len(rows)))}
    disjoint, end = [], -1
    for i in sorted(range(len(rows)), key=lambda i: (rows[i]['support_interval_ms'][1], rows[i]['anchor_ms'])):
        left, right = rows[i]['support_interval_ms']
        if left > end:
            disjoint.append(i)
            end = right
    cohorts['EARLIEST_FINISH_DISJOINT_SUPPORT'] = disjoint

    action = {}
    for key in states:
        if key == parent:
            p = [None]*len(rows)
            signals = ['ESCALATE_ONLY_NO_BALANCED_TRAINING']*len(rows)
        else:
            z = acts[(raw, key)]
            p = softmax(z/temperature)[:, 0].tolist()
            signals = [action_ns['research_action_recommendation'](action_profile, float(v))['signal']
                       if abs(float(a[0]-a[1])) <= 10*temperature else 'ESCALATE_OOD_ACTION_LOGIT_SHIFT'
                       for a, v in zip(z, p)]
        action[key] = dict(prob_parent_raw_correct=p, recommendations=signals,
            raw_input_logits=acts[(raw, key)].tolist(), original_torch_inference_executed=False,
            pure_original_recommendation_executed=(key != parent),
            model_or_trade_permission=False)

    results = []
    for arm in freeze['arms']:
        z = scores[(arm['renderer'], arm['sha256'])]
        p = softmax(z)
        ac = action[arm['sha256']]
        costs = [3.*(not bool(c)) if a == 'RESEARCH_ONLY_ACT_CANDIDATE' else .5
                 for c, a in zip(parent_correct, ac['recommendations'])]
        metrics = {}
        for name, indices in cohorts.items():
            metrics[name] = {**metric(p, z, labels, indices),
                'mean_parent_raw_answer_action_cost': sum(costs[i] for i in indices)/len(indices),
                'action_counts': dict(Counter(ac['recommendations'][i] for i in indices))}
        results.append({**arm, 'metrics': metrics, 'numpy64_logits': z.tolist(),
            'numpy64_raw_probabilities': p.tolist(), 'action': ac,
            'native_all_arm_quality_comparison_complete': False})
    parity = {}
    actual_current = {}
    for renderer in renderer_names:
        price_err = scores[(renderer, current)]-saved_scores[renderer]
        act_err = acts[(renderer, current)]-saved_acts[renderer]
        price_choices = scores[(renderer, current)].argmax(-1)
        parity[renderer] = dict(price_max_abs_error=float(np.max(np.abs(price_err))),
            price_rmse=float(np.sqrt(np.mean(price_err**2))),
            action_max_abs_error=float(np.max(np.abs(act_err))),
            argmax_agreements=int(np.sum(price_choices == saved_scores[renderer].argmax(-1))),
            rows=len(rows), bitwise_equal=False, error_is_not_global_candidate_bound=True)
        actual_current[renderer] = {name: metric(softmax(saved_scores[renderer]), saved_scores[renderer], labels, indices)
                                   for name, indices in cohorts.items()}

    prior = np.array([freeze['existing_train_prior']]*len(rows))
    # Original Python validate/apply executes on original typed profile. The
    # softmax input below is F64 from saved actual logits, explicitly not the
    # original owner's Torch-F32 softmax pipeline.
    calibrated = np.array([price_ns['apply'](price_profile, p.tolist()) for p in softmax(saved_scores[raw])])
    baselines = {
        'EXISTING_TRAIN_LAPLACE_PRIOR': {n: metric(prior, None, labels, idx) for n, idx in cohorts.items()},
        'CURRENT_V3_PURE_APPLY_ON_F64_SOFTMAX_OF_SAVED_NATIVE_RAW_LOGITS': {
            n: metric(calibrated, None, labels, idx) for n, idx in cohorts.items()},
        'ALWAYS_ESCALATE': {n: dict(rows=len(idx), mean_parent_raw_answer_action_cost=.5) for n, idx in cohorts.items()}}
    result = dict(schema='heptatrader.fresh-cached-head-numpy64-audit.v1',
        status='INDEPENDENT_NUMPY64_AUDIT_COMPLETE_NATIVE_CACHE_RESUME_UNKNOWN',
        source_script_sha256=sha(read(__file__)), freeze_sha256=freeze_sha, dataset_sha256=data_sha,
        native_unknown_resume_job_id='1a23523725c-50d7-1d8c',
        native_v1_failed_job_id='1a2351edc1c-50d7-1d3d', original_freeze_modified=False,
        rows=len(rows), class_counts=dict(Counter(labels)), cohort_indices=cohorts,
        arms=results, baselines=baselines, saved_native_current_metrics=actual_current,
        observed_current_reconstruction_errors=parity, source_tensor_identity=source_identity,
        cached_feature_identity=cache_pins,
        parent_raw_correct_numpy64=parent_correct.tolist(),
        parent_raw_minimum_argmax_gap=float(np.min(np.diff(np.sort(scores[(raw, parent)], axis=-1)[..., -2:], axis=-1))),
        original_torch_v2_action_function_executed=False,
        original_pure_price_validate_apply_executed=True, original_pure_action_profile_and_recommendation_executed=True,
        native_all_arm_quality_comparison_complete=False,
        new_encoder_forwards=0, numpy_head_evaluations=len(rows)*len(renderer_names)*len(states),
        new_gradients=0, new_optimizer_steps=0, production_adopted=False,
        financial_profit_measured=False, statistical_independence_proven=False,
        runtime=dict(numpy=np.__version__, scipy=scipy.__version__,
            wall_seconds=time.monotonic()-started, self_cpu_seconds=time.process_time()-cpu_started,
            max_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024))
    args.output.mkdir(mode=0o700, exist_ok=False)
    out = args.output/'RESULT_NUMPY64.private.json'
    b = canonical(result)+b'\n'
    out.write_bytes(b)
    print(json.dumps(dict(path=str(out), sha256=sha(b), rows=len(rows), disjoint=len(disjoint),
        class_counts=result['class_counts'], parity=parity, runtime=result['runtime'])))


if __name__ == '__main__':
    main()
