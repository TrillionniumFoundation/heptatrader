# Selected ACT output target identity

This isolated change makes the selected output's trained correctness event explicit. It does not modify an objective, label, probability, temperature, model, calibration, trading policy, or existing immutable candidate.

The v8 training target is saved frozen-parent answer correctness. The ACT features are produced by the child model, while the returned PRICE7 is the calibrated child output. These identities must not be conflated.

The producer emits selected-price-output.v2 with an action_correctness_basis derived from the already validated candidate. The owner checks the exact canonical basis before releasing output; canonical comparison distinguishes false from numeric zero. The basis names the target parent, feature child, declared answer rule, available label-source links, action profile, and returned PRICE profile. Missing source/profile links remain explicit nulls rather than invented digests. It states that the score is not established as correctness of the returned child answer, a calibrated natural-population probability, or execution-success probability.

Existing valid payload/candidate bytes are not migrated. New runtime source pins and a new output schema are required; this is not a production deployment. Legacy v1 output is rejected by the new validator. The separate probability-vector fix is inherited from the explicitly named base commit, not reimplemented here.

Manufactured qualification executes the actual final callback dictionary and real owner._output. It does not run the full authenticated callback, GPU, model, native registry, or producer admission. Tests cover target/source/profile substitutions, new child/natural/trade claims, false-versus-zero typing, missing/extra/legacy basis, unchanged probabilities, and None/OOD preservation. Existing synthetic owner/controller fixtures are updated to the new output schema; they remain subject to the repository's full CI.

Base: aa21444857b5a8af6dfb93b1eb5c11e7826f39f7, on the separate probability-vector repair branch. This change must remain a distinct review/commit and must not modify that branch's already running qualification.

A class-prior correction alone cannot resolve target mismatch. Any prior-shift conversion requires the same correctness event, calibrated source scores, class-conditional invariance, and an applicable target prior. No correction is applied here.

The candidate's existing action support boolean is included in the basis. A missing or explicitly unsupported profile cannot release a non-null action probability, matching the existing inference's absence behavior. Label-source links remain nullable together; this change does not invent a stricter historical-source admission rule.

The complete action_inference report is not exported by this patch. In particular its OOD reason and full support diagnostic are not newly bound in the selected output. Existing None abstention semantics are preserved; the target basis and candidate profile identity are the narrower new contract.
