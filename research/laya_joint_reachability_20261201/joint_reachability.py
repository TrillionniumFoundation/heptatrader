"""Joint scorer.1/scorer.3 reachability on original Laya cached states.

Reads original artifacts only. This is a frozen-prefix real-arithmetic
effective-weight analysis, not a new full-checkpoint/device execution.
The archive is development data; no fresh quality or financial claim.
"""
from pathlib import Path
import argparse
import base64
import hashlib
import json
import math
import platform
import struct
import time
import numpy as np
import scipy
from scipy.special import ndtr

def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def tensors(path):
    raw = path.read_bytes()
    n = struct.unpack('<Q', raw[:8])[0]
    h = json.loads(raw[8:8+n])
    body = raw[8+n:]
    out = {}
    for k, v in h.items():
        if k == '__metadata__':
            continue
        a,b = v['data_offsets']
        dt = {'F32':'<f4','F16':'<f2','BOOL':'?'}[v['dtype']]
        out[k] = np.frombuffer(body[a:b], dtype=dt).reshape(v['shape']).copy()
        assert np.isfinite(out[k]).all()
    return out


def gelu(x):
    return x*ndtr(x)


def radius_root(gap, linear, quadratic):
    """Stable positive root of linear*r + quadratic*r*r = gap."""
    assert gap > 0 and linear >= 0 and quadratic >= 0
    if quadratic == 0:
        return gap/linear if linear > 0 else float('inf')
    return 2*gap/(linear+math.sqrt(linear*linear+4*quadratic*gap))


def guarded_threshold(value):
    """Downward guard for a numerical threshold, not directed interval proof."""
    return math.nextafter(value*(1.-1e-10), 0.)


def profile_radius_root(gap, gnorm, coeff_a, coeff_b, u_norm, w_norm, denom, act_cost2):
    """Necessary bound-crossing radius, with global relative limit r/2.

    The envelope relaxes upstream/final-row coupling. Its crossing is not
    a feasible edit. Return the excluded side of a numerical F64 bracket.
    """
    def bound(r):
        r1=min(r*u_norm, math.sqrt(max(0., .25*r*r*denom-act_cost2)))
        r3=r*w_norm
        return r3*gnorm+r1*(coeff_a+r3*coeff_b)
    lo=2*math.sqrt(act_cost2/denom)
    if bound(lo)>=gap:
        return lo
    hi=max(.005,lo*2)
    while bound(hi)<gap:
        hi*=2
    for _ in range(80):
        mid=(lo+hi)/2
        if bound(mid)<gap:
            lo=mid
        else:
            hi=mid
    return lo


def main(root):
    ROOT=Path(root)
    start = time.perf_counter()
    cpu_start=time.process_time()
    cache = ROOT/'cached'
    manifests = json.loads((cache/'MANIFEST.private.json').read_text())['files']
    old = tensors(ROOT/'audit/originals/parent_adapter.safetensors')
    current = tensors(ROOT/'audit/originals/latest_adapter.safetensors')
    original_identities={}
    for name,expected in [
        ('parent_adapter.safetensors','52adec4b889f2898d554877e3534f3121503f88850920868e9adc5b6547a7a73'),
        ('latest_adapter.safetensors','94a8a2275e92fa6343b5c2b662c3a440c3cc870f067d73e86bb1c0069b880ee0')]:
        original_raw=(ROOT/'audit/originals'/name).read_bytes()
        assert digest(original_raw)==expected
        original_identities[name]=dict(bytes=len(original_raw),sha256=expected)
    parent_manifest=json.loads((ROOT/'audit/originals/parent_candidate.json').read_text())
    current_manifest=json.loads((ROOT/'audit/originals/latest_candidate.json').read_text())
    assert current_manifest['parent_id']==parent_manifest['candidate_id']
    assert current_manifest['base_id']==parent_manifest['base_id']
    assert parent_manifest['action_head_trained'] is False
    assert current_manifest['action_adapter_validation']['parent_action_adapter_present'] is False
    assert current_manifest['action_adapter_validation']['missing_parent_action_effect']=='ZERO_B_INITIALIZATION'
    assert not any('.act_head.' in k for k in old)
    assert current_manifest['profile']['per_layer_relative_limit']==.005
    assert current_manifest['profile']['global_relative_limit']==.0025
    norm_source_identity={}
    for name,expected in [
        ('job_source/model.py','64bfa801f4d98c795f64d76fedea70c377b5b9225a26d73c426893e5338be29d'),
        ('source/resident_model.py','5d4c0dc65fd5b765f4f01e949220854a352ef5cb2e984e5551d2470ec4f34cdb')]:
        raw_source=(ROOT/'audit/originals'/name).read_bytes()
        assert digest(raw_source)==expected
        norm_source_identity[name]=dict(bytes=len(raw_source),sha256=expected)
    selected = json.loads((ROOT/'selected_base_tensors.private.json').read_text())
    s = {}
    for k, v in selected['selected'].items():
        raw = base64.b64decode(v['data_base64'], validate=True)
        assert digest(raw) == v['sha256']
        s[k] = np.frombuffer(raw, '<f2').astype(float).reshape(v['shape'])
    raw = (ROOT/'audit/originals/SCORER_BASE.bin').read_bytes()
    assert digest(raw) == 'f4d03f3d03dd5e8e96864649ec48a8483fe5fdd89f5542f98d7d47a6d0fbe672'
    scorer_base_identity=dict(bytes=len(raw),sha256=digest(raw))
    base_u = np.frombuffer(raw[:1179648], '<f2').astype(float).reshape(768,768)
    base_b = float(np.frombuffer(raw[1179648:1179650], '<f2')[0])
    base_w = np.frombuffer(raw[1179650:], '<f2').astype(float).reshape(768)
    def matrices(a):
        # Match the original norm-report's represented F32 effective matrices,
        # then widen those words for the real-arithmetic model. This does not
        # assert equality with every possible nested-LoRA device forward.
        u = base_u.astype('f4')
        u[:4] += a['model.scorer.1.B'] @ a['model.scorer.1.A']
        w = base_w.astype('f4') + (a['model.scorer.3.B'] @ a['model.scorer.3.A']).ravel()
        return u.astype(float),w.astype(float)
    up,wp = matrices(old)
    uc,wc = matrices(current)
    action_w = s['act_head.2.weight'].astype('f4')
    action_w[:,:64] += current['model.act_head.2.B'] @ current['model.act_head.2.A']
    action_w=action_w.astype(float)
    current_action_delta=action_w-s['act_head.2.weight']
    current_action_cost2 = float(np.sum(current_action_delta**2))
    denom = float(np.sum(up**2) + np.sum(wp**2) + np.sum(s['act_head.2.weight']**2))
    r_layer1 = .005*np.linalg.norm(up)
    r_layer3 = .005*np.linalg.norm(wp)
    r_global = .0025*math.sqrt(denom)
    r_u_global = min(r_layer1, math.sqrt(r_global*r_global-current_action_cost2))
    archived_norm=json.loads((cache/'R0_KEEP.candidate.private.json').read_text())['norm']['layers']
    represented_norms={
        'scorer.1':dict(base_squared=float(np.sum(up**2)),delta_squared=float(np.sum((uc-up)**2))),
        'scorer.3':dict(base_squared=float(np.sum(wp**2)),delta_squared=float(np.sum((wc-wp)**2))),
        'act_head.2':dict(base_squared=float(np.sum(s['act_head.2.weight']**2)),delta_squared=current_action_cost2)}
    norm_delta={name:{key:represented_norms[name][key]-archived_norm[name][key] for key in ['base_squared','delta_squared']}for name in represented_norms}
    assert all(abs(v)<1e-12 for d in norm_delta.values() for v in d.values())

    records = []
    for line in (cache/'JOURNAL.jsonl').read_text().splitlines():
        rec = json.loads(line)
        if rec.get('event') == 'CACHE_PARITY_CHECKED' and not rec['grad_enabled'] and len(rec['row_ids'])==1:
            records.append(rec)
    assert len(records)==84
    assert len({(r['profile'],r['row_ids'][0]) for r in records})==84
    raw_features = []
    for rec in records:
        name = rec['raw_tensor_artifact']['name']
        raw = (cache/name).read_bytes()
        assert digest(raw)==manifests[name]['sha256']==rec['raw_tensor_artifact']['sha256']
        raw_features.append(tensors(cache/name))
    m = np.concatenate([x['m'] for x in raw_features]).astype(float)
    saved_g = np.concatenate([x['g'] for x in raw_features]).astype(float)
    saved_score = np.concatenate([x['original_price'] for x in raw_features]).astype(float)
    saved_act = np.concatenate([x['original_act'] for x in raw_features]).astype(float)
    x = (m-m.mean(-1,keepdims=True))/np.sqrt(m.var(-1,keepdims=True)+1e-5)
    x = x*s['scorer.0.weight'] + s['scorer.0.bias']
    zp = x@up.T+s['scorer.1.bias']
    zc = x@uc.T+s['scorer.1.bias']
    gp,gc = gelu(zp),gelu(zc)
    score_p,score_c = gp@wp+base_b,gc@wc+base_b
    assert np.array_equal(np.argmax(score_c,axis=-1),np.argmax(saved_score,axis=-1))

    # GELU phi' extrema at +/-sqrt(2), and |phi''| <= sqrt(2/pi).
    # L=1.13 and M=0.8 strictly exceed those mathematical constants.
    L,M = 1.13,.8
    report_rows=[]
    for i,rec in enumerate(records):
        winner=int(np.argmax(score_p[i]))
        pairs=[]
        for j in range(7):
            if j==winner:
                continue
            dx=x[i,winner]-x[i,j]
            dz=zp[i,winner,:4]-zp[i,j,:4]
            dg=gp[i,winner]-gp[i,j]
            # Derivation: integrate the difference of activation increments.
            c=L*np.linalg.norm(dx)+M*min(np.linalg.norm(x[i,winner]),np.linalg.norm(x[i,j]))*np.abs(dz)
            gnorm=float(np.linalg.norm(dg))
            coeff_a=float(np.linalg.norm(wp[:4]*c))
            coeff_b=float(np.max(c))
            linear_w_bound=r_layer3*gnorm
            mixed_coeff=coeff_a+r_layer3*coeff_b
            bounds={
                'JOINT_ORIGINAL_LAYER_AND_GLOBAL':linear_w_bound+r_u_global*mixed_coeff,
                'JOINT_ORIGINAL_LAYERS_GLOBAL_IGNORED':linear_w_bound+r_layer1*mixed_coeff,
            }
            gap=float(score_p[i,winner]-score_p[i,j])
            linear=float(np.linalg.norm(wp)*gnorm+np.linalg.norm(up)*coeff_a)
            quadratic=float(np.linalg.norm(up)*np.linalg.norm(wp)*coeff_b)
            r_lower_layer=radius_root(gap,linear,quadratic)
            r_lower_profile=profile_radius_root(gap,gnorm,coeff_a,coeff_b,
                float(np.linalg.norm(up)),float(np.linalg.norm(wp)),denom,current_action_cost2)
            pairs.append(dict(rival=j,parent_gap=gap,last_layer_bound=float(linear_w_bound),
                first_layer_contrast_coeff=float(mixed_coeff),
                pair_coefficient_c=c.tolist(),feature_difference_norm=gnorm,
                upstream_input_difference_norm=float(np.linalg.norm(dx)),
                upstream_preactivation_difference=dz.tolist(),
                radius_bound_coefficients=dict(linear=linear,quadratic=quadratic),
                necessary_relative_radius_lower=dict(common_layer_global_ignored=guarded_threshold(r_lower_layer),
                    common_layer_with_half_global=guarded_threshold(r_lower_profile)),
                unguarded_numerical_threshold=dict(common_layer_global_ignored=r_lower_layer,
                    common_layer_with_half_global=r_lower_profile),
                joint_bound={k:float(v) for k,v in bounds.items()},
                remaining_gap_lower={k:float(gap-v) for k,v in bounds.items()},
                strict={k:bool(gap>v) for k,v in bounds.items()}))
        report_rows.append(dict(profile=rec['profile'],row_id=rec['row_ids'][0],
            file=rec['raw_tensor_artifact']['name'],feature_sha256=rec['raw_tensor_artifact']['sha256'],winner=winner,
            necessary_relative_radius_lower={k:min(p['necessary_relative_radius_lower'][k] for p in pairs)
                for k in ['common_layer_global_ignored','common_layer_with_half_global']},pairs=pairs))
    # Changing scorer leaves pooled state fixed and changes only three [0,1]
    # probability summaries. k/255 is fixed. Protecting ACT decisions is much
    # weaker than preserving ACT logits exactly, and is stated separately.
    act_gap_weights=action_w[0]-action_w[1]
    act_any_price_bound=float(L*np.linalg.norm(act_gap_weights)*np.linalg.norm(s['act_head.0.last4'][:,:3],2)*math.sqrt(3))
    min_act_margin=float(np.min(saved_act[:,0]-saved_act[:,1]))
    names=['JOINT_ORIGINAL_LAYER_AND_GLOBAL','JOINT_ORIGINAL_LAYERS_GLOBAL_IGNORED']
    by_profile={}
    for profile in sorted({r['profile'] for r in report_rows}):
        rows=[r for r in report_rows if r['profile']==profile]
        by_profile[profile]=dict(rows=len(rows),radius_lower={
            k:dict(minimum=float(min(r['necessary_relative_radius_lower'][k] for r in rows)),
                median=float(np.median([r['necessary_relative_radius_lower'][k] for r in rows])),
                minimum_multiple_of_original_005=float(min(r['necessary_relative_radius_lower'][k] for r in rows)/.005))
            for k in ['common_layer_global_ignored','common_layer_with_half_global']})
    result=dict(schema='hepta-laya-joint-scorer-reachability-development-v1',
        scope='FROZEN_CACHED_PREFIX_REAL_ARITHMETIC_EFFECTIVE_WEIGHTS',
        data_scope='ORIGINAL_32_TRAIN_PLUS_10_HISTORICAL_PER_RENDERER_ALL_DEVELOPMENT',
        gradient_calls=0,optimizer_steps=0,full_model_forwards=0,rows=84,pair_checks=504,
        cached_real_scorer_row_evaluations=168,
        full_encoder_or_upstream_evaluations=0,
        numerical_runtime=dict(python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__,
            analytic_dtype='float64',matrix_reconstruction_dtype='float32_then_widen'),
        up_rank_constraint_relaxed=True,rank_relaxation='Any 4x768 upstream update allowed for upper bound, containing every rank-2 final adapter.',
        arbitrary_factor_gauge_float32_certified=False,device_roundoff_certified=False,
        input_identities=dict(adapters=original_identities,
            original_norm_contract_sources=norm_source_identity,
            selected_base_header=dict(bytes=selected['header_bytes'],sha256=selected['header_sha256'],
                model_file_size_bytes=selected['size'],whole_model_current_sha256_reverified=False),
            additional_selected_tensors=dict(bytes=selected['selected_bytes'],
                tensors={k:dict(shape=v['shape'],dtype=v['dtype'],sha256=v['sha256'])for k,v in selected['selected'].items()}),
            scorer_base_selected_range=scorer_base_identity),
        source_norm_contract=dict(center='parent_effective reset after restore_parent; not original base-only or current-centered',
            scorer_parent_adapters_included=True,parent_action_adapter_absent=True,parent_action_effect='ZERO_B_INITIALIZATION',
            action_parent_is_base_weight=True,current_action_delta_is_current_minus_parent=True,
            represented_f32_norm_reconstruction=represented_norms,
            differences_from_archived_f64_norm_summations=norm_delta),
        implementation_parity=dict(current_logit_max_abs=float(np.max(np.abs(score_c-saved_score))),
            current_gelu_max_abs=float(np.max(np.abs(gc-saved_g))),
            current_argmax_matches_saved=True,parent_current_argmax_same=bool(np.array_equal(np.argmax(score_p,-1),np.argmax(score_c,-1)))),
        radii=dict(upstream_layer=float(r_layer1),last_layer=float(r_layer3),global_effective=float(r_global),
            upstream_global_envelope=float(r_u_global),current_act_frozen_cost2=current_action_cost2),
        summary={k:dict(all_pairs_strict=all(p['strict'][k] for row in report_rows for p in row['pairs']),
            numerically_excluded_rows=sum(all(p['strict'][k] for p in row['pairs']) for row in report_rows),
            numerically_excluded_pairs=sum(p['strict'][k] for row in report_rows for p in row['pairs']),
            minimum_remaining_gap=float(min(p['remaining_gap_lower'][k] for row in report_rows for p in row['pairs'])))for k in names},
        necessary_radius_by_profile=by_profile,
        radius_lower_scope='Numerical necessary-threshold estimates in real-arithmetic frozen-prefix effective-weight model; not an exact interval certificate, a feasible edit, or a recommended new production radius. Common per-layer r; second convention sets global relative radius r/2.',
        radius_threshold_guard=dict(relative_downward_margin=1e-10,final_nextafter_toward_zero=True,
            directed_interval_arithmetic_used=False),
        act_decision_protection=dict(current_action_weights_fixed=True,any_price_probability_simplex_gap_change_bound=act_any_price_bound,
            saved_minimum_ACT_minus_ESCALATE_margin=min_act_margin,strict_decision_preservation_in_real_arithmetic=bool(min_act_margin>act_any_price_bound),
            conditional_on_saved_reference_margin_as_real_arithmetic_anchor=True,
            exact_act_logits_preserved=False,device_roundoff_bound_claimed=False),
        equations=dict(pair_coefficient='c_k = 1.13 ||x_i-x_j|| + .8 min(||x_i||,||x_j||) |z_i,k-z_j,k|',
            pair_bound='r3 ||g_i-g_j|| + r1 (||w_parent[:4] .* c|| + r3 max(c))',
            proof='For phi GELU, phi prime has Lipschitz constant <=.8 and absolute value <=1.13. Decompose each paired activation increment, apply Cauchy-Schwarz over editable rows, then over final row perturbation.'),
        rows_private=report_rows,cpu_seconds=time.process_time()-cpu_start,wall_seconds=time.perf_counter()-start)
    (ROOT/'JOINT_REACHABILITY.private.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    safe={k:v for k,v in result.items() if k!='rows_private'}
    safe['public_summary_contains_private_features_or_weights']=False
    (ROOT/'JOINT_REACHABILITY.safe.json').write_text(json.dumps(safe,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ['rows_private','equations','input_identities']},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-root',required=True)
    main(parser.parse_args().input_root)
