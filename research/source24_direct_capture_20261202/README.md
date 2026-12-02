# Fixed research quotes and frozen Laya comparison

This directory contains a bounded direct-IB research collector, a cryptographic
and semantic importer, and head-level quality audits of pre-existing Laya
adapters. It does not change production source admission, execution readiness,
historical orders, model selection, or broker permissions.

## Actual study status

The one predeclared 45-minute PAPER quote session ran from December 1, 2026,
23:09:48.833 to 23:54:48.907 New York time (December 2, 04:09:48.833 to
04:54:48.907 UTC). Its three files preserve every collected callback, with a
16 MiB maximum per file. Four outbound message kinds were used: StartApi,
request live data type 1, one EUR/CASH/IDEALPRO/USD subscription, and cancellation
of that market-data subscription. No order message was permitted or sent.

Full-file and record-chain verification recovered 524 actual quote samples.
Original row equations yielded 17 mature 300-second rows. Only two complete
input-and-outcome support intervals are mutually disjoint; even those do not
establish statistical independence. Ten quote gaps exceeded 30 seconds, and
source24 coverage remained 1/24 usable probes against the original 20/24 minimum.
The collector therefore establishes present read-only feed availability, not
restored production readiness.

All 14 method/renderer arms were frozen before accessing new labels. They
contain ten unique adapter files and twelve distinct adapter/renderer pairs.
The historical parent's RAW answer correctness is the common ACT target.
ACT input is RAW for every arm. The original current candidate is objective
v8 with RAW PRICE input as well; original binding checks and all 32 calibration
training receipts confirm this. COMPACT PRICE remains a separate research arm.

## Three different execution claims

1. The native CPU sidecar loaded the actual complete checkpoint, used the
   original tokenizer and renderer, and performed 34 full forwards: seventeen
   rows times two renderers. Every saved cache followed exact `torch.equal`
   PRICE and ACT full-forward/head-replay checks. GPU visibility was empty,
   with a two-CPU quota, 6 GiB memory bound, nice 15, and 600-second timeout.
2. That run failed before writing its aggregate result. An earlier JavaScript
   JSON round-trip had changed two calibration-spec literals from float `1.0`
   and `0.0` to integer `1` and `0`. Their values are equal, but the original
   Python canonical profile hash correctly rejects the altered representation.
   The failure and all thirty-four complete caches are retained. The technical
   resume restores the exact typed profile from the already-frozen complete
   candidate, preserves its original profile ID, and reuses every cache.
   Its remote dispatch returned an unresolved launch state. It was not retried
   under another key, and no completed native resume result is claimed.
3. A separately identified local NumPy64 audit reads the exact cached features
   and original head weights. It follows the nested LoRA equations without a
   rounded merged-weight shortcut. It executes the original pure calibration
   validation/application and action recommendation functions. It performs no
   encoder forward or optimization. This is an independent numerical audit,
   not the original Torch resume or an identical F32 execution.

`FRESH_EVALUATION_PUBLIC_SUMMARY.json` preserves all fourteen audit rows and
the separate metrics from the incumbent's saved native logits. NumPy64
reconstruction of those incumbent logits differs by at most 9.82e-7 for PRICE
and 1.89e-4 for ACT, with all 34 PRICE argmax decisions agreeing. These observed
errors are not a global floating-point bound for every candidate.

## Observed model quality

All-row NumPy64 results on the seventeen fixed research rows:

| PRICE input | Arm | NLL | Brier | Correct |
| --- | --- | ---: | ---: | ---: |
| RAW | Historical parent | 2.321978 | 1.008411 | 2/17 |
| RAW | Current KEEP | 2.319637 | 1.007534 | 2/17 |
| RAW | Direct last-row / identical GD proxy | 2.308287 | 1.003270 | 2/17 |
| RAW | AdamW PRICE, existing 64-step arm | 2.319410 | 1.007449 | 2/17 |
| COMPACT | Historical parent | 2.043617 | 0.864358 | 6/17 |
| COMPACT | Current KEEP | 2.042717 | 0.864250 | 6/17 |
| COMPACT | Direct last-row / identical GD proxy | 2.038370 | 0.863732 | 6/17 |
| COMPACT | AdamW PRICE, existing 64-step arm | 2.042630 | 0.864240 | 6/17 |
| Constant | Existing training Laplace prior | 1.613760 | 0.775805 | 7/17 |

The direct and GD-proxy artifacts are byte-identical within each renderer, so
their identical quality cannot demonstrate superiority of direct editing over
GD. Other old AdamW arms are included in the JSON summary; no arm was refitted
on these labels. All fourteen arms select ESCALATE under the original ACT
branch formula, for action cost 0.5 per row. The historical parent has no
supported action profile and therefore also escalates.

The two-row disjoint-support subset does not support a significance claim.
For example, COMPACT direct editing reduces its NLL from 1.977600 to 1.974650
but increases its Brier score from 0.831928 to 0.832251. The existing prior also
outperforms the raw model heads here. No profitability, production improvement,
independent-sample claim, or general model-capability improvement follows.

The extra current v3 calibration diagnostic applies the original frozen Python
function to F64 softmax of saved native RAW logits. Its NLL is 1.613522 and its
Brier score 0.775717. The label explicitly preserves the F64 input difference;
it is not described as the original owner's Torch-F32 softmax execution.

## Code and verification

- `research_capture.py` and `capture_engine.py` retain the exact fixed collector.
- `research_import.py` verifies hashes, canonical records, callback pairs,
  clock order, causal cutoffs, original source pins, and source separation.
- `test_research_import.py` contains eleven synthetic tests, including an
  original-row differential test, forged/rehashed sample rejection, early-end
  rejection, future-known-at rejection, endpoint/path gaps, and farm semantics.
- `original_row_source/` contains unchanged source-code snapshots needed by
  those differential tests. It contains no broker data or model tensors.
- `fresh_sidecar.py` is the original native run, retained with its known
  final-baseline serialization failure.
- `fresh_sidecar_resume.py` is the reviewed cache-only recovery code whose
  remote dispatch remains unresolved. It does not call the encoder.
- `numpy_fresh_audit.py` is the separately executed local numerical audit.
- `SOURCE_MAPPING_AUDIT.md` records the exact scope and original mathematics.

Run the synthetic importer tests from this directory:

```sh
python -m unittest -v test_research_import.py
```

Real replay additionally requires the private original manifest, adapters,
checkpoint selections, frozen study contract, dataset, and all recorded caches.
Those bytes are deliberately not committed to this source branch. There is no
fixture that silently substitutes toy data for the actual experiment.

## Remaining work

The native all-arm aggregate comparison is incomplete because the recovery
dispatch is unresolved. The fixed study's sparse coverage and single-session
scope also remain limitations. Independent investigation of size-only streaming
updates must preserve this original price-callback-only primary study; it may
not retroactively manufacture newer price-change timestamps or choose rows by
their labels.
