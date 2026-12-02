"""Mechanism experiment, not a Hepta checkpoint evaluation or paper reproduction.

Compare closed-form and gradient readout edits under a controlled rendering shift.
Run from the standard runtime with numpy. No downloads or target-model execution.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np


def nullspace_basis(columns: np.ndarray, rtol: float = 1e-10) -> np.ndarray:
    """Basis of the left null space, avoiding I-Q Q.T cancellation."""
    u, s, _ = np.linalg.svd(columns, full_matrices=True)
    rank = int(np.sum(s > (s[0] * rtol if len(s) else 0)))
    return u[:, rank:]


def orthogonal_complement(columns: np.ndarray, rtol: float = 1e-10) -> np.ndarray:
    z = nullspace_basis(columns, rtol)
    return z @ z.T


def constrained_edit(keys, targets, preserve, rtol=1e-10):
    """min ||D||_F subject to D keys=targets, D preserve=0 when feasible.

    The returned residual is the exact algebraic feasibility diagnostic up to
    floating-point arithmetic. Callers must decide tolerances and reject failures.
    """
    z = nullspace_basis(preserve, rtol)
    a = z.T @ keys
    u, values, vh = np.linalg.svd(a, full_matrices=False)
    # A tolerance only relative to max(singular_values(a)) would turn pure
    # projection roundoff into a fictional editable direction. Anchor it to K.
    floor = max(float(np.linalg.norm(keys, 2)) * rtol, np.finfo(float).tiny)
    keep = values > floor
    inverse = (vh[keep].T / values[keep]) @ u[:, keep].T
    delta = targets @ inverse @ z.T
    residual = targets - delta @ keys
    scale = max(float(np.linalg.norm(targets)), 1e-30)
    active = values[keep]
    return delta, {
        "relative_target_residual": float(np.linalg.norm(residual) / scale),
        "preservation_residual": float(np.linalg.norm(delta @ preserve)),
        "projected_rank": len(active),
        "available_nullity": z.shape[1],
        "singular_value_floor": floor,
        "projected_condition": float(active[0] / active[-1]) if len(active) else None,
    }


def gradient_fit(keys, targets, preserve=None, steps=1000):
    """Full-batch squared-error gradient baseline; explicit count, no autograd."""
    p = np.eye(keys.shape[0]) if preserve is None else orthogonal_complement(preserve)
    effective = p @ keys
    lr = 0.95 / np.linalg.norm(effective, 2) ** 2
    delta = np.zeros((targets.shape[0], keys.shape[0]))
    for _ in range(steps):
        delta -= lr * ((delta @ keys - targets) @ keys.T @ p)
    return delta


def run_seed(seed):
    rng = np.random.default_rng(seed)
    d, ds, dn, do, out = 16, 4, 4, 4, 3
    # A random rotation prevents hand-crafted canonical coordinate shortcuts.
    q, _ = np.linalg.qr(rng.normal(size=(d, d)))
    semantic, nuisance, old = q[:, :ds], q[:, ds:ds+dn], q[:, ds+dn:ds+dn+do]
    desired = rng.normal(size=(out, ds))
    old_map = rng.normal(size=(out, do))
    base = old_map @ old.T
    # In the source rendering, nuisance is perfectly correlated with meaning.
    train_s = rng.normal(size=(ds, 24))
    keys = semantic @ train_s + nuisance @ train_s
    residual = desired @ train_s
    old_anchors = old @ rng.normal(size=(do, 32))
    # Same semantic items with independent rendering variation provide an
    # invariance constraint. They introduce no new target labels.
    paired_keys = semantic @ train_s + nuisance @ rng.normal(size=(dn, 24))
    paired_difference = paired_keys - keys
    preserve = np.concatenate([old_anchors, paired_difference], axis=1)
    constrained, diagnostics = constrained_edit(keys, residual, preserve)
    augmented_keys = np.concatenate([keys, paired_keys, old_anchors], axis=1)
    augmented_targets = np.concatenate([residual, residual, np.zeros((out, old_anchors.shape[1]))], axis=1)
    random_delta = rng.normal(size=constrained.shape)
    random_delta *= np.linalg.norm(constrained) / np.linalg.norm(random_delta)
    algorithms = {
        "unchanged": np.zeros_like(constrained),
        "direct_source": residual @ np.linalg.pinv(keys, rcond=1e-10),
        "gradient_source": gradient_fit(keys, residual),
        "direct_invariance": constrained,
        "gradient_invariance": gradient_fit(keys, residual, preserve),
        "direct_augmented": augmented_targets @ np.linalg.pinv(augmented_keys, rcond=1e-10),
        "gradient_augmented": gradient_fit(augmented_keys, augmented_targets),
        "random_same_norm": random_delta,
    }
    # All evaluation draws are disjoint from fitting/invariance observations.
    test_s = rng.normal(size=(ds, 2048))
    test_o = old @ rng.normal(size=(do, 2048))
    test_keys = {
        "source": semantic @ test_s + nuisance @ test_s,
        "reversed": semantic @ test_s - nuisance @ test_s,
        "independent": semantic @ test_s + nuisance @ rng.normal(size=(dn, 2048)),
    }
    targets = desired @ test_s
    scores = {}
    for name, delta in algorithms.items():
        row = {
            "delta_norm": float(np.linalg.norm(delta)),
            "old_output_max_abs_change": float(np.max(np.abs(delta @ test_o))),
        }
        for rendering, h in test_keys.items():
            pred = (base + delta) @ h
            row[rendering + "_rmse"] = float(np.sqrt(np.mean((pred - targets) ** 2)))
            row[rendering + "_accuracy"] = float(np.mean(np.round(pred, 12).argmax(axis=0) == targets.argmax(axis=0)))
        scores[name] = row
    # An impossible request must remain marked impossible. The protected key is
    # exactly also a requested nonzero edit key: D k=0 and D k=r cannot both hold.
    one_key = semantic[:, :1]
    _, impossible = constrained_edit(one_key, np.ones((out, 1)), one_key)
    # A dense empirical guard can consume the full feature space; an apparent
    # exact repair cannot be honestly declared in that case either.
    _, full_guard = constrained_edit(keys, residual, q)
    return {"seed": seed, "scores": scores, "feasible": diagnostics,
            "infeasible_overlap": impossible, "full_rank_guard": full_guard}


def main():
    started = time.perf_counter()
    results = [run_seed(seed) for seed in range(32)]
    summary = {}
    for name in results[0]["scores"]:
        summary[name] = {}
        for metric in results[0]["scores"][name]:
            values = np.array([r["scores"][name][metric] for r in results])
            mean = float(values.mean())
            se = float(values.std(ddof=1) / np.sqrt(len(values)))
            summary[name][metric] = {"mean": mean, "seed_se": se,
                                     "seed_mean_95pct_normal": [mean - 1.96 * se, mean + 1.96 * se]}
    output = {
        "kind": "synthetic_mechanism_ablation_not_checkpoint_quality",
        "seeds": 32, "heldout_items_per_seed_per_rendering": 2048,
        "backward_steps_per_gradient_arm": 1000,
        "numpy_version": np.__version__, "wall_seconds": time.perf_counter() - started,
        "summary": summary, "raw": results,
        "interpretation": [
            "Equal-label source fitting is underidentified; it can encode prompt nuisance.",
            "Paired-rendering constraints identify an invariant update only when the requested edit is geometrically feasible.",
            "Gradient baselines with the same invariance information also recover the invariant solution; this is not evidence of universal superiority to backpropagation.",
            "This readout-level construction assumes fixed upstream features and does not prove rollout or real-world benefit.",
        ],
    }
    path = Path(__file__).with_name("prompt_invariant_edit_results.json")
    path.write_text(json.dumps(output, indent=2))
    print(json.dumps({"result_path": str(path), "wall_seconds": output["wall_seconds"],
                      "summary": {name: {k: v["mean"] for k,v in metrics.items()} for name,metrics in summary.items()},
                      "max_feasible_relative_residual": max(r["feasible"]["relative_target_residual"] for r in results),
                      "infeasible_overlap_residual_range": [min(r["infeasible_overlap"]["relative_target_residual"] for r in results), max(r["infeasible_overlap"]["relative_target_residual"] for r in results)],
                      "full_rank_guard_residual_range": [min(r["full_rank_guard"]["relative_target_residual"] for r in results), max(r["full_rank_guard"]["relative_target_residual"] for r in results)]}, indent=2))


if __name__ == "__main__":
    main()
