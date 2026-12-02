# Owned read-only feed capacity recovery

This explicit owner command repairs one existing capacity failure: a content-addressed read-only feed configured for 1 GiB may be moved to a content-addressed 2 GiB configuration, using the **same verified runtime** and changing only its unit's configuration path. It is a bounded configuration change, not an automatic storage growth policy. It does not edit the existing trainer/evaluator recovery allowlist.

The default command produces a reviewable plan without filesystem or service mutations. Application requires that exact plan digest. The owner verifies the current effective feed command, current effective trainer guard and original capacity configuration, the complete frozen runtime inventory, and existing state/filesystem reserves. A single additional 65 MiB segment/metadata allowance accounts for the legacy collector's boundary-based capacity check; the limit is not represented as a hard filesystem quota.

Only the feed is stopped and started. Existing unit drop-ins, resource controls, trading settings, training/evaluation processes, runtime bytes and all model selections are preserved. Old immutable history is rehashed after the bounded restart observation; the collector log must preserve its old prefix. Mutable progress/producer-lock files are explicitly separate. A new healthy process does not prove fresh market observations, usable labels or model quality.

The owner stages a new immutable config and records its before state and mutation intent. Ordinary failures compensate by restoring the exact old unit through the existing checked snapshot replacement. A failure after rename is reconciled from actual bytes rather than a success flag. Concurrent foreign unit changes are preserved and reported; they are not overwritten during compensation. Failed prefixes remain evidence. Process-crash recovery and unbounded autonomous retries are not provided.

Private instance configuration, history manifests, paths and operational receipts belong only in the local owner evidence directory. This repository contains generic source, hermetic tests and aggregate validation; it must not receive private user configuration or quote histories.

## Validation

The focused hermetic controls cover the concrete service-change risks: no-write plan, exact one-field switch, unchanged history/runtime/other units, start failure compensation, failure after a completed rename, foreign-owner refusal, history tamper, configuration tamper, symlink rejection, forbidden quota/authority changes and existing reserve exhaustion. These tests create temporary local files and a fake service boundary; they do not contact systemd, a broker, a model or a live feed.
