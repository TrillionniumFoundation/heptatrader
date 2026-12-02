# Direct research quotes and the pinned Laya row mathematics

This study collects a new, bounded `DIRECT_IB_RESEARCH` source. It does not restore the production gateway, adjudicate an unresolved historical order, or admit the new source as `REAL_PAPER_RUNTIME`. The original admission guard is loaded unchanged and is tested to reject the research source.

## Fixed sampling protocol

One isolated SDK session starts on 2026-12-02 at 04:09:48.833 UTC and has a planned end at 04:54:48.833 UTC. This is December 1, 23:09:48.833 through 23:54:48.833 in New York. The planned elapsed duration is 2,700 seconds. Three consecutive 900-second files belong to this same session. Every file has a hard 16 MiB maximum; earlier evidence is never deleted to make room. This was fixed before reading any capture labels.

The protocol SHA-256 is `e6a4b97a8ae729b1dab7a46afb57de3ac76d43dcc6d09cb00feefcfe8567afc9`. The collector is `3f9fcedc430c36d20e0f5f3440ce8e277851f3baf990a4b0b7c668811aa7974f`; the capture engine is `6d5d7cc80ffaafb7c5a7011dee0ba39b5bfd2ba1722f3e700a96faa9483c3221`. The engine retains the reviewed exact outbound allowlist: StartApi, request real-time type 1, subscribe once to EUR/CASH/IDEALPRO/USD, and cancel that market-data subscription at shutdown. There is no order placement, modification, cancellation, global cancellation, account query or reconnect in this collector.

The collector records callback evidence before admitting samples. Each sample requires the exact expected PAPER account identity, type 1, a current scoped positive farm state stable for at least 0.5 seconds, and two actually observed quote legs younger than 5 seconds. Connecting message 2119 clears the legs and waits. Actual disconnect 2103 and transport/data-loss messages remain fatal for the session. A later positive state cannot heal a true disconnect inside this capture. These semantics follow the official IBKR error-code table: <https://www.interactivebrokers.com/docs/tws-api/doc/error/codes>.

Sampling checks once per second and emits only when the actual latest callback time advances. It does not manufacture a new quote timestamp when the price remains unchanged. The quote timestamp is the maximum of the bid and ask local callback timestamps; the known-at timestamp is the append time of the sample record. Neither timestamp is represented as a broker exchange timestamp. The callback stream, sample stream, farm transitions and send attempts remain available for independent replay.

## Original source pins

The deployment bundle inspected is `08082d837b9c3d27ed2dc8dd1c87250536880120abec26a9861f983e7c08e223`. These are complete-file SHA-256 values, not a claim of a single cross-file atomic snapshot.

| File | SHA-256 |
| --- | --- |
| `data.py` | `4872d45df535f787fbc92dfb6af0df5e5bb7570dd2bc636a6ed9dae7da172f9e` |
| `laya_cell/resident_data.py` | `b39fd1470c56f53f6753f5fcd22f3de2f6ce678aa4b052319e5cae9fa1fba5c1` |
| `laya_cell/dataset.py` | `bdc75bbfbe2b6d6ff674d36b86ddc5502f263cb5cca7ba3f01fb9cb878fea22b` |
| `laya_cell/source_readiness.py` | `30c2fddec8277c552cdccd63ce41f9ad09fdefd9084a68855d639bf129b552bf` |
| `laya_cell/integrity.py` | `85b038abf31b281a6972d48ac2ed96c2124353f47c17316dcdb10b331de01694` |

The importer compiles selected, unchanged pure AST definitions from these exact sources. It does not import a service CLI or bypass `read_quotes`, `read_source`, archive proof verification, or the original production-source guard. Its one small forecast wrapper uses the same historical-suffix, sample, state and question equations and changes the scope to an explicit research scope. It is not a production data adapter.

## Mathematical mapping

1. Verify complete sealed segment bytes, receipt SHA, exact canonical JSON, sequence, record hash chain, segment-to-segment file hash links, fixed protocol, and completion reason. A short failed capture cannot count as a completed planned segment.
2. Independently replay all allowlisted sends and farm, type, account, and price callbacks. Every admitted sample must equal the latest eligible raw bid/ask pair, with the same callback clocks and generation. Rehashing a fabricated sample does not pass this check.
3. Preserve the actual callback timestamp and known-at append timestamp. Compute the midpoint from the decimal representations of the bid and ask, and then convert to the original binary64 midpoint representation. Filter by the fixed segment-end cutoff; never interpolate a missing quote.
4. Use the original `contiguous_history` implementation. It selects the latest causal suffix, breaks on an observed raw or selected gap above 30,000 ms, thins selected points by at least 10,000 ms, caps at 24 points, and requires at least 6 for a row.
5. Use the original `make_sample`, all 16 feature calculations, sample identity and `label` functions. The primary result horizon stays 300 seconds. The endpoint is the first actual quote at or after the due time and must arrive within 5,000 ms of due; the whole outcome path must have no gap above 30,000 ms. The endpoint must be known at the analysis cutoff.
6. Keep the original target: `10000 * (outcome_mid / anchor_mid - 1) / 100`. Its unit is 100 times the fractional underlying mid-price return. The classifier uses `bisect_right([-10, -3, -1, 1, 3, 10], target_scaled * 100)`. This is a price-outcome label, not execution profit or a broker NAV value.
7. Emit a new research dataset schema and scope, including source segment identities, original source pins, source and outcome receipt identities, and the unchanged false production-admission flag. Synthetic differential tests compare the research row projection with the original row function; actual research records are never relabelled as a real production dataset to enter that function.

The importer adds a conservative freshness check at record append time, after the collector's check. If a leg becomes stale in that short interval it is excluded. Its wall-clock lower-bound check of the farm stability interval is also conservative. These checks do not prove exchange time, authenticated host clock accuracy, or an independently signed broker feed. The fixed collector source and retained process identity are part of the evidence boundary.

## Source24 means coverage

The original source24 assessment is replayed with its exact 24 one-minute starts, 60-second input grace, 300-second horizon, 5-second endpoint allowance, and minimum 20 usable probes. It chooses an input using only the quotes known at that input time; future prices do not choose the anchor. The latest source must also be fresh, and there must be enough earlier history. The replay's output is wrapped in a research-only schema; a mathematically complete coverage result cannot change production readiness or authorize a training window.

Fifteen minutes is insufficient for source24 even with continuous perfect data. Thirty minutes can still fail the earlier-history boundary depending on the start's phase within the wall-clock minute. This is why the complete fixed capture is 45 minutes. It does not mean any completed duration guarantees usable quotes or labels: missing endpoints, stale legs and path gaps remain real exclusions.

## Statistical limits

Mature row count and independent evidence are different quantities. Six selected history points separated by at least 10 seconds span at least 50 seconds. Adding the 300-second outcome interval gives a support interval of at least 350 seconds per primary row. Therefore a 2,700-second capture can contain at most 7 fully disjoint such support intervals; one 900-second segment can contain at most 2. With 24-point histories the span is often at least 530 seconds, reducing practical counts further.

The report computes the maximum cardinality subset of the actual fixed closed support intervals with earliest-finish interval scheduling. A shared endpoint does not count as disjoint. Even disjoint time intervals do not prove statistical independence in a common market session. The original minimum-new-rows count of 16 remains a count condition. It cannot be converted to 16 independent model-efficacy observations by emitting more dense anchors.

Predictive comparisons on this capture must keep model and preprocessing identities fixed, report all-row and disjoint-subset results separately, retain original class imbalance, and state that this is one research market session. Model losses or action labels do not establish financial profitability. No label or quality result is filled in here before its actual fixed cutoff is verified.

## Verification status at preparation

The original-source pins and original production-source refusal guard passed. Eleven synthetic importer tests passed, including differential row equality, endpoint and path-gap preservation, future-known-at rejection, duplicate JSON rejection, order and account refusal, raw-pair reconstruction, correct 2119/2103 distinction, and early-end refusal. A bounded unsealed schema smoke check independently reconstructed 33 quote pairs from the first 741 actual events. That smoke check did not assess labels, model quality or a complete sealed segment. The completed segment and model results must be recorded separately when available.
