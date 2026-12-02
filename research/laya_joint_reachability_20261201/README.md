# Joint reachability of the two editable Laya PRICE layers

## Result and scope

The original two-layer edit domain does not reach a different PRICE argmax on any of the 84 captured singleton states. There are 42 states under each of two renderers: 32 original training examples and 10 historical examples. All of these data are now development data. The computation checks all six rivals of each incumbent winner, for 504 pairwise bounds.

This conclusion concerns the **real-arithmetic network built from the reconstructed F32 effective matrices, with the captured upstream marker states held fixed**. It is a mathematical upper-bound argument with numerical F64 evaluation. It is not an interval-arithmetic certificate for the whole GPU implementation, arbitrary LoRA factor gauges, or future observations. The observed agreement of a reconstructed incumbent with the archive is a diagnostic, not a uniform bound over all edited checkpoints.

At the original per-layer relative limit 0.005 and global relative limit 0.0025, all 504 pairwise bounds remain strictly below the parent score gap. The smallest remaining gap is approximately 0.00969630. Even after removing the global constraint and retaining only the two per-layer limits, every pair remains excluded; the smallest remaining gap is approximately 0.00964237. Removing the global constraint enlarges the domain and supplies a useful result independent of global-budget bookkeeping.

No candidate is applied, no parameter radius is enlarged, and no financial improvement is claimed. Zero gradients and zero full-model forwards are used. The analysis evaluates analytic head functions on existing captured states.

## Source contract and the norm center

The pinned upstream Laya implementation is [common.py at a4a8921afebfd852bba0000475cfb6ab737a124c](https://github.com/NandhaKishorM/laya/blob/a4a8921afebfd852bba0000475cfb6ab737a124c/laya/common.py). Its scorer is:

`LayerNorm(768) -> Linear(768,768) -> GELU -> Linear(768,1)`.

The Hepta cell profile permits a rank-two adapter on the first four rows of `scorer.1` and a rank-one adapter on the single row of `scorer.3`. It freezes the encoder, marker extraction, LayerNorm, and biases. The resident profile additionally contains a separately learned ACT adapter, which this analysis holds fixed at its current value.

The original `ResidentDecisionCell.restore_parent` loads the parent adapter and then rebuilds `parent_effective` from each full effective layer. `TradingDecisionCell.norm_report` uses `parent_effective[name]` for both the center and the denominator. Thus the scorer center includes the parent adapter; it is not the raw pretrained scorer and is not the current scorer.

The parent artifact has only the four scorer factor tensors. Its manifest says `action_head_trained=false`. The current manifest explicitly records `parent_action_adapter_present=false` and `missing_parent_action_effect=ZERO_B_INITIALIZATION`. The resident action wrapper initializes B to zero. Therefore the parent ACT effective matrix equals its pretrained base matrix. In this particular lineage, the current ACT effective displacement is its current effective matrix minus that base. This is why the action denominator uses the base action matrix and why its existing displacement consumes the joint budget.

The script pins both adapter file hashes, checks this lineage and the zero-parent-action statements, and checks the profile limits. It reconstructs the F32 effective matrices and compares their norm quantities with the archived original norm report:

| Layer | Parent squared Frobenius norm | Current minus parent squared displacement |
|---|---:|---:|
| scorer.1 | 383.3194572721932 | 0.00003646943082607498 |
| scorer.3 | 0.1734202543456792 | 0.000003811941200678466 |
| act_head.2 | 0.685321368550472 | 0.000001894826630247443 |

The reconstructed versus archived differences are at most 5.6e-17 for these F64 summations. This checks the intended center and denominators. It does not establish arbitrary-factor forward equality.

Source identities used for this contract are in the safe summary: the archived model wrapper has SHA256 `64bfa801f4d98c795f64d76fedea70c377b5b9225a26d73c426893e5338be29d`, and the resident wrapper has SHA256 `5d4c0dc65fd5b765f4f01e949220854a352ef5cb2e984e5551d2470ec4f34cdb`.

## Parent-centered notation

For one observed state, let x_i be the fixed post-LayerNorm vector for answer option i. Let U, b, w, c be the parent effective first-layer weight, frozen first-layer bias, parent effective final row, and frozen scalar final bias. Write

\[
z_i=Ux_i+b,\qquad g_i=\phi(z_i),\qquad s_i=w^Tg_i+c,
\]

where phi is the exact GELU function, applied coordinatewise. Let S be the first four coordinates. An allowed edited scorer is U+E and w+v, with E supported only on those first four rows. The per-layer budgets imply

\[
\|E\|_F\le a=0.005\|U\|_F,
\qquad \|v\|_2\le b_w=0.005\|w\|_2.
\]

Numerically a=0.0978927292081 and b_w=0.00208218787784. This formulation starts at the parent itself. It therefore includes the existing parent-to-current displacement and does not mistakenly grant a fresh full ball around the current candidate.

The final rank-two adapter constraint is relaxed to allow any four-row E. The difference between two rank-two adapters can itself have rank four, so enforcing rank two on E would incorrectly exclude allowed states. Our relaxation includes the entire real effective-weight domain and can only make the impossibility bound harder to satisfy.

With the resident global constraint and the current ACT adapter held fixed, define

\[
D=\|U\|_F^2+\|w\|_2^2+\|A_{\rm parent}\|_F^2,
\quad d_A^2=\|A_{\rm current}-A_{\rm parent}\|_F^2.
\]

Then a conservative upstream envelope is

\[
a_G=\min\left(a,\sqrt{0.0025^2D-d_A^2}\right)
=0.0489818223065.
\]

The expression does not charge the last-layer displacement again inside the square root. This deliberately relaxes the coupling between E and v: it grants each its separate maximum. An upper bound remains valid on the larger set.

## The paired GELU bound

For phi(t)=t Phi(t), where Phi is the normal CDF and varphi its density,

\[
\phi'(t)=\Phi(t)+t\varphi(t),\qquad
\phi''(t)=(2-t^2)\varphi(t).
\]

The first derivative has extrema at plus/minus sqrt(2), giving absolute maximum below 1.13. The second derivative has absolute maximum sqrt(2/pi), below 0.8. We use L=1.13 and M=0.8, so |phi'|<=L and phi' is M-Lipschitz.

For scalars alpha, beta, u, v, split

\[
\begin{aligned}
&\phi(\alpha+u)-\phi(\alpha)-\phi(\beta+v)+\phi(\beta)\\
&=[\phi(\alpha+u)-\phi(\alpha+v)]
 +[\phi(\alpha+v)-\phi(\alpha)-\phi(\beta+v)+\phi(\beta)].
\end{aligned}
\]

The first term is bounded by L|u-v|. Integrating the difference of phi' over a displacement v bounds the second by M|alpha-beta||v|. Swapping the roles gives the analogous bound using |u|. For row e_k of E, define

\[
c_k=L\|x_i-x_j\|_2
+M\min(\|x_i\|_2,\|x_j\|_2)|z_{i,k}-z_{j,k}|.
\]

It follows that the change in the paired hidden-coordinate contrast satisfies

\[
|[\phi(z_{i,k}+e_k^Tx_i)-\phi(z_{i,k})]
-[\phi(z_{j,k}+e_k^Tx_j)-\phi(z_{j,k})]|
\le \|e_k\|_2c_k.
\]

This contrast bound is much sharper for similar options than adding two independent absolute-logit bounds.

The edited pairwise score change is exactly

\[
v^T(g_i-g_j)+(w_S+v_S)^T(\Delta g_{i,S}-\Delta g_{j,S}).
\]

Apply Cauchy-Schwarz across the four rows, then triangle and Cauchy-Schwarz to the final-row perturbation:

\[
\boxed{
|(s_i'-s_j')-(s_i-s_j)|
\le b_w\|g_i-g_j\|_2
+a\left(\|w_S\odot c\|_2+b_w\max_k c_k\right).
}
\]

Replace a by a_G when using the global constraint. Both changes and their mixed interaction are included. If this bound is strictly below the parent winner-versus-rival gap, that rival cannot overtake the winner anywhere in the relaxed domain.

Each of the 504 private pair records stores the parent gap, feature difference norm, preactivation differences, four c values, both upper bounds, and both remaining margins. No labels are used to establish these inequalities.

## Necessary radius estimates

Two conventions are reported. First, both layers share relative radius r and the global constraint is ignored. Let U_n=||U||F, w_n=||w||2, G=||g_i-g_j||2, A=||w_S elementwise c||2, B=max(c). The pairwise bound is

\[
B_{ij}(r)=\alpha r+\beta r^2,
\quad \alpha=w_nG+U_nA,
\quad \beta=U_nw_nB.
\]

For parent gap q, the smallest positive bound-crossing radius has the stable expression

\[
r_{ij}=\frac{2q}{\alpha+\sqrt{\alpha^2+4\beta q}}.
\]

For the second convention, the global relative radius is r/2 and current ACT remains fixed. Replace r U_n by min(r U_n, sqrt(r^2 D/4-d_A^2)) and find the monotone crossing by numerical bisection. For each observed state, take the minimum over its six rivals; summarize the minimum and median of those 42 row thresholds for each renderer.

| Radius convention | Renderer | Minimum row threshold | Median row threshold | Minimum / original 0.005 |
|---|---|---:|---:|---:|
| Shared layer r; global ignored | RAW | 0.05505909 | 0.07945587 | 11.0118 |
| Shared layer r; global ignored | COMPACT | 0.07255472 | 0.08198330 | 14.5109 |
| Shared layer r; global r/2 | RAW | 0.07359669 | 0.10403772 | 14.7193 |
| Shared layer r; global r/2 | COMPACT | 0.09501949 | 0.10705959 | 19.0039 |

These are **numerical estimates of necessary thresholds**, with a 1e-10 relative downward guard and a final nextafter toward zero. They are not exact interval enclosures. Passing a threshold only means this particular upper bound no longer rules out a flip. It does not construct an edit, prove feasibility, meet the rank constraint, improve quality, or justify changing the production profile.

## ACT protection and its limits

Laya feeds ACT a pooled 768-vector plus four scalars: top probability, top1-minus-top2 probability, normalized entropy, and option count divided by 255. Scorer edits leave the pooled vector and option count fixed but can change the first three scalars. Each belongs to [0,1], so their joint displacement norm is at most sqrt(3).

Let V be the corresponding three columns of the ACT first linear layer and q the difference of its two final effective rows. The real head's ACT-minus-ESCALATE score changes by at most

\[
1.13\|q\|_2\|V\|_2\sqrt 3 = 0.597561254.
\]

The smallest archived ACT-minus-ESCALATE margin is 2470.372925. Thus, conditional on the frozen real-arithmetic reference, even arbitrary PRICE probability changes cannot alter the ACT choice while its weights stay fixed. This preserves the decision, not exact ACT logits, and can preserve an undesirable all-ACT behavior. It is not a proof of useful NDU control or a GPU roundoff certificate.

## Provenance and replay

The original archives supply the parent/current adapter, scorer matrix bytes, manifests, source wrappers and captured states. A single additional read on pocket4 obtains 7,680 selected bytes: scorer LayerNorm bias/weight, scorer first-layer bias, the ACT final matrix, and the last four columns of the ACT first matrix. The full model file has 643,835,514 bytes. Its 17,504-byte safetensors header hashes to `22ab94329063133fdd2944997b906bb6076d2cfd3e43eb05d7ea92187e9c3984`, matching the archived header. The read observes stable inode, size and modification time before/after. **This does not re-hash or attest the entire current model file.** Selected tensor hashes and process receipts are retained privately.

The replay loads each selected cache only after checking its complete SHA256 against the original private manifest and capture journal. It rebuilds the parent and current scorer from the represented matrices and reports a current-versus-archive maximum logit difference of about 2.26113e-6; all 84 current argmax choices match. This check supports the frozen-prefix reconstruction only. It is never substituted for a bound on every edited F32 model.

Run with Python, NumPy and SciPy:

```bash
OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 python3 joint_reachability.py --input-root /path/to/private-evidence
```

The public files contain code, proof, aggregate safe results and source/weight hashes. Raw cache vectors, row identifiers, original weight factors, detailed pair records, private source wrappers and remote read receipts belong only in the private evidence package.

## Consequences for the next experiment

Repeating either backpropagation or direct editing within this domain cannot change classification choices in the real frozen-prefix model on these observed states. Small calibration or NLL changes remain possible; the bound does not rule those out. A new accuracy or end-to-end value experiment needs a justified change in the editable representation, support, contract or data. The observation favors diagnosing missing state/semantic features and action-control interfaces before spending more compute on the same four upstream rows and tiny final-row ball. It does not establish global impossibility of Hepta Neuron, nor does it compare unseen financial performance.
