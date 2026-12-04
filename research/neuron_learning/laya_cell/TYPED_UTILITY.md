# Typed NDU measurements and committed output replay

The legacy native `utility` operation attached the same `return-divided-by-100bps`
unit identity to dimensionless Brier loss and to realized USD divided by 100.
The arithmetic alone cannot distinguish these quantities. The new
`typed_utility` operation gives them distinct unit and coefficient identities.
The old operation retains its original arithmetic and receipt identity.

## Measurement contracts

| Profile | Instant contribution | Interpretation |
| --- | --- | --- |
| `NEGATIVE_MEAN_MULTICLASS_BRIER_V1` | `-brier_i / n` | Dimensionless prediction diagnostic |
| `MEAN_REALIZED_NET_USD_DIV100_V1` | `net_usd_i / (100 * n)` | Mean observed net USD divided by 100 |

Both profiles use the existing native Q32 recursive utility implementation.
The typed coefficient binds the profile, measurement digest and
`MEAN_THEN_EVENT_DISCOUNT` aggregation. The native bridge rejects missing or
unknown profiles, missing measurement identities and out-of-range normalized
contributions. Each response echoes the exact profile and measurement identity;
the Python wrapper checks both.

Prediction measurements sort observations by physical anchor time and outcome
receipt identity before applying the existing one-hour exponential discount.
Without Q32 rounding the reported initial utility is

`U = -(1/n) * sum_i brier_i * exp(-(t_i - t_0) / 3600000)`.

It is a discounted mean contribution, not an undiscounted Brier mean or profit.
Balanced optimizer order must not reverse the physical clock. Duplicate outcome
identities are rejected. The measurement commits the measured **loss sequence**;
the ordinary helper does not independently authenticate a model forward or
recover complete probability vectors from a loss.

The financial head continues to use its actual observed reward labels as the
utility input. Its Huber fitting loss is not substituted for realized USD.
Neither native profile grants model selection, deployment or broker authority.

## Raw and calibrated output audit

`utility_audit` reconstructs both output stages from an existing resident
candidate's committed forward records:

```bash
python -m laya_cell.utility_audit \
  --candidate /absolute/candidate/artifact \
  --job /absolute/control/jobs/job.json \
  --native /absolute/new/hepta-trader-neuron-native \
  --native-sha256 VERIFIED_SHA256 \
  --output /absolute/new-utility-audit.json
```

The candidate, job and dataset are parsed and hashed from the same bounded byte
snapshots. The audit verifies the adapter hash, full registered objective,
candidate/job identities, dataset identity, parent, time window and output
contract. Registered v5 uses calibration v1; v6/v7 use v2; v8 uses v3. A
self-consistent but downgraded or jointly altered contract is rejected.

Training rows are reconstructed from that exact dataset object. The existing
calibration verifier then checks row identities, labels, outcome availability,
raw probability digests, input identities and the complete refitted calibration
and training measurement. All source file hashes are checked again at the end.

The raw and calibrated measurements additionally bind the candidate identity,
complete stored forward record and, for calibrated output, calibration profile.
Recomputation uses F64 probabilities reconstructed from recorded F32 outputs,
then the native Q32 recurrence. It does not claim bit parity with a historical
GPU F32 loss calculation. It does not independently rerun the encoder or prove
future predictive value. The file reports these boundaries explicitly.

The ordinary resident training utility remains the raw-output diagnostic made
at the existing point in the training lifecycle. The separate audit supplies
the calibrated comparison without rewriting historical proposals or receipts.

## Release compatibility

Updated training requires a binary advertising `utility_capabilities` with
`heptatrader.typed-utility.v1` and both profiles. All three affected training
entry points check this before loading a model or running a forward/optimizer.
Resident input and parent-lineage validation still precede that capability check,
so a malformed job retains its original diagnostic and never reaches the GPU.
A Python-only rollout with an old binary therefore fails before expensive work.
There is no silent fallback to ambiguous old units.

Build the resident adapter using `integrate_resident_native` and the existing
`build_native.py` with the pinned, unmodified Hepta core source. Prepare a new
immutable configuration containing the new native path and its verified hash,
then use the existing `install_resident --stage-only` path to prepare a joint
package. Code-only `configuration_for_release` intentionally requires an
unchanged binary and is not the protocol-upgrade path. Validate the prepared
configuration and capability response before any separately authorized service
switch. Retain the previous package/configuration for rollback.

No live service switch is performed by the audit or the tests. Historical
candidate/job/native identities must not be updated to match a new release.

## Verification performed for this change

- Five actual Rust bridge tests passed against the pinned six-crate native core.
  They cover units, measurement binding, invalid Brier contributions and legacy
  arithmetic/response shape.
- Fifteen Python measurement and replay tests passed, including same-adapter
  manifest replacement, changed probabilities, label/time/input mismatches,
  objective mutation, calibration downgrade and old-binary preflight rejection.
- Thirty existing calibration tests passed unchanged.
- Forty-three targeted CPU tests passed in the deployed Python dependency
  environment: the fifteen new cases plus job admission, lineage, row accounting,
  optimizer rollback, tiny-model v5/v6 training and calibration tests. GPU
  visibility was disabled, and no production model or production ledger was used.
- The first full CI found eighteen learning-fixture errors; these identified an
  early capability check obscuring existing input errors and two mock ports
  missing that capability. The fixes preserve input diagnostics and extend the
  mock interface. A separate regression asserts rejection before GPU/model load.
- Eight core-suite failures reproduced on the untouched base commit. A real CLI
  invocation in source-loss and shadow fixtures leaked its private process umask
  into later tests. Those fixtures now establish their own private mask and
  restore the original, including when reused by settlement tests. All 165
  affected-module tests pass together, without changing production permission
  checks or the CI test list. The first fixture-only correction exposed the
  settlement fixture's dependence on the leaked mask; that failed run is retained.
- The revised full learning lane passed all 1,054 tests. Full core CI remains a
  separate required acceptance check, not inferred from those learning results.
- An old deployed binary and the newly built binary produced exactly identical
  complete responses to a fixed legacy request; the old binary rejected the new
  capability query. An isolated audit also rebuilt a real candidate's pinned
  calibration and both native output utilities without loading its model.

The last audit's private rows, candidate contents and output measurements are
not included in this repository. Full repository CI and future model quality
are separate checks; these results do not stand in for either.
