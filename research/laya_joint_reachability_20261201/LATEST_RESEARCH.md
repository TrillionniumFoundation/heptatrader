# Weight-space programming: verified source and method audit

Research cutoff: 2026-12-01, America/New_York. Source dates below are manuscript submission/revision dates, not search-engine crawl dates. This note and the accompanying mechanism experiment are intermediate research work for the Hepta checkpoint investigation; they do not claim an independent financial result.

## Newly relevant primary sources

| Source | Latest verified date | Actual release/reproducibility | What matters for Hepta |
|---|---|---|---|
| [Edits Without Abilities](https://arxiv.org/html/2611.39858v1) | Manuscript Nov 29; official code commit Dec 1 | [misraj-ai/wsp-vlm](https://github.com/misraj-ai/wsp-vlm), commit `0f800bf2bb292cef4040d00bb440da5da5e86e21`; [bundle](https://huggingface.co/datasets/Misraj/wsp_bundle/tree/main), [runs](https://huggingface.co/datasets/Misraj/wsp_runs/tree/main), [test](https://huggingface.co/datasets/Misraj/wsp_vl_test/tree/main) | Formatting and token-phase edits can improve a proxy without improving underlying perception. Teacher-forced effects can reverse in autonomous rollouts. Freeze model, tokenizer/template, decoding, grading and split together. |
| [WEBench: Generalization, Explainability and Limitation of Weight-Space Programming](https://arxiv.org/html/2611.37841v2) | Nov 30 v2 | [StanfordBioinformatics/WEBench](https://github.com/StanfordBioinformatics/WEBench); root/readme and task harness publicly readable, full recursive Git tree response failed in this session | Exact structural recovery is most credible when weights determine the answer. Recovering missing features from stored moments requires a full-rank identifiable moment system; unseen distributions remain a failure mode. |
| [WeightCode: Installing New Capabilities into Neural Networks via Weight-Space Programming](https://arxiv.org/html/2611.25476v2) | Nov 26 v2 | [Gen-Verse/WeightCode](https://github.com/Gen-Verse/WeightCode), observed commit `297c24db4b63c09a78d3552ac5f90865eaf95c9a`; SCAN replay command and artifacts released | Recompute a program's directions for each checkpoint; copying an old delta is not equivalent. Strict paper policy excludes label-target solvers. Repository ridge-head example explicitly is not a reported paper program. |
| [Do We Really Need an LLM for Weight-Space Programming?](https://arxiv.org/pdf/2611.34612) | Nov 27 v2 | Paper lists [synsis/weight_space_programming](https://github.com/synsis/weight_space_programming), but repository lookup returned 404 in this session | Forward-only residual ridge, protected Fisher gate, moment correction, and frozen-feature span limits supply useful analytic diagnostics. They are optimization/parameter fitting even without backpropagation. Official implementation not reproduced. |
| [Steering Out of the Loop](https://arxiv.org/abs/2611.38097) | Nov 26 v1; verified arXiv has no Dec 1 revision, despite a secondary index date | [Yangxinyee/steering-out-of-the-loop](https://github.com/Yangxinyee/steering-out-of-the-loop) | Controls for decoding and answer-format reach are mandatory before calling a repair a new reasoning ability. |
| [Bench the Weights](https://arxiv.org/html/2611.37936v1) | Nov 27 | [Rhine-AI-Lab/BenchTheWeights](https://github.com/Rhine-AI-Lab/BenchTheWeights): harness released; 42 real tasks scheduled Dec 8; promised Dec 1 bug-injection directory was absent from retrieved tree | Several faults may need a joint repair. Rejecting every individually unhelpful change can discard the right compound repair. Full benchmark reproduction remains blocked on task release. |
| [wtable-lm](https://weights-as-code.pages.dev/) | Nov 30 | [Kim-Ai-gpu/wtable-lm](https://github.com/Kim-Ai-gpu/wtable-lm); model/table assets not released | Most bytes are corpus statistics; a 103M transformer still uses backpropagation. Its advertised edit overlay changes external memory, not weights. Do not count this as a direct weight-editing reproduction. |

Additional established sources: [Sparks official report](https://rikiyat.github.io/blog/weight-space-programming/), [official logs](https://github.com/RikiyaT/lm_understand-logs), [WSP-Scope full manuscript](https://arxiv.org/html/2611.09382v1), [OpenWSP full manuscript](https://arxiv.org/html/2611.36676v1), [AlphaEdit](https://github.com/jianghoucheng/AlphaEdit). REA in the relevant coding-agent context is the [morluto/rea](https://github.com/morluto/rea) agent/runtime framework, not a named closed-form neural editing algorithm. Separate unrelated robotics papers using the same acronym.

## Transfer failure is a constraint/identifiability problem

Given an editable linear layer W, target activation keys K and desired residual outputs R, ordinary least-norm editing solves Delta K=R. If all source examples confound semantic content with one renderer, it can fit the renderer-correlated direction. Repeating an optimizer on the same source information cannot identify the intended invariant extension.

Use paired renderings of the same semantic state. Form U from protected old-task keys and differences between matched renderer keys. For an orthonormal basis Z of null(U transpose), constrain Delta=B Z transpose. Define A=Z transpose K. Then the minimum-norm exact edit is:

`Delta = R pinv(A) Z transpose`, feasible iff `R = R pinv(A) A`.

This protects the sampled subspace and rendering differences, conditional on frozen upstream features. It does not prove correctness on unseen semantic states or changed rollouts. If U spans the full editable feature space, only Delta=0 is exactly preserving. If K is in span(U), a nonzero R is incompatible. The correct result is rejection or movement upstream, not a very large pseudoinverse edit.

### Numerical contract

Do not form `P=I-U pinv(U)` and decide the numerical rank of `P K` relative only to its own largest singular value. In full-rank and near-protected cases, floating-point cancellation leaves approximately 1e-15 residuals; a relative pseudoinverse can magnify this into a false edit. Compute Z explicitly with full SVD and keep singular values of A only above an absolute threshold derived from `||K||2`, as well as any conditioning/trust-region limit. Return nullity, retained rank, singular-value floor, target residual, preservation residual and edit norm. Check again after parameter storage/quantization.

## Actual mechanism ablation completed here

Files: `prompt_invariant_edit.py`, `prompt_invariant_edit_results.json`. NumPy 2.3.5, 32 seeds/orthogonal feature rotations, 24 source cases, 2048 fresh cases per seed per renderer, three renderings, eight arms. This is a synthetic mechanism experiment, not a Hepta checkpoint or official-paper reproduction.

Source-only closed-form editing and 1000-step gradient fitting both scored 100% on the source renderer, 31.65% on a reversed nuisance renderer, and 65.26% on an independent nuisance renderer. Giving the same paired invariance information to either the constrained direct solver or constrained gradient baseline recovered 100% on all three synthetic domains. Old-task outputs stayed within numerical roundoff. Norm-matched random edits changed old outputs and did not recover performance. Full-rank protection and a protected target key both returned relative target residual 1 after the pseudoinverse fix. These results demonstrate the need for identifying information; they do not establish that no-gradient editing beats backpropagation.

## Useful analytic building blocks

1. A protected quadratic gate solves `min 0.5 d^T A d - mu^T d`, `Q^T d=0`. With Z spanning null(Q transpose), `d=Z (Z^T A Z)^-1 Z^T mu`. For positive definite A this is the exact constrained optimum. It still requires independently valid tail/normal labels or analytic targets.
2. Residual ridge with frozen features X solves `Delta=R X^T (X X^T+lambda I)^-1`. If protected, replace X by Z transpose X and map back with Z transpose. Report proxy-objective optimum separately from nonlinear end-to-end gain.
3. Frozen-feature impossibility: for sample-feature matrix Phi including bias, minimum squared target error is `||(I-Phi pinv(Phi))Y*||F^2`. A nonzero residual cannot be removed by readout-only edits.
4. Moment-based missing-input recovery: stored filter means/variances identify mean m and covariance C only when the corresponding linear system has full rank. With observed y=Nx, the best linear predictor is `m+C N^T (N C N^T)^-1 (y-Nm)`. Folding this into an input layer is analytic; distributional and covariance assumptions must be tested.
5. GELU and recurrent/termination gates must be evaluated in autonomous execution. A good one-step residual or teacher-forced objective need not improve first-passage, reset, continuation, or global value.

## Required Hepta comparisons

Freeze the data cutoff and keep development/selection separate from a future untouched evaluation. Use no edit, analytic edit, same-support/same-information backpropagation, paired-renderer versions of both, ICL/decoder controls when appropriate, and norm-matched random direction. Measure worst-renderer behavior, preserved ACT/state signals, calibration, termination/reset validity and full NDU objective in addition to fitting loss. Account for encoder capture, forward requests, labels/analytic targets, backward work, solver CPU, storage rounding and rollback. A weight checksum alone does not bind the tokenizer, renderer, action semantics or evaluation protocol.
