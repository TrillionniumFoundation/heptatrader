# A bounded correction to the read-only EUR/USD diagnostic

The existing quote diagnostic treats IBKR message 2119 as an immediate loss of the CASH farm. IBKR's current [official error-code documentation](https://www.interactivebrokers.com/docs/tws-api/doc/error/codes) defines 2119 as **connecting**, 2103 as **disconnected**, and 2104 as a positive connection notification. A diagnostic that exits on 2119 can miss the subsequent connection and actual quote callbacks.

This directory preserves the exact original diagnostic, an isolated v2 copy, its complete patch, and offline checks. It is a research branch. The production Execution and Tool Gateway, their recovery checks, and their training inputs are outside this change.

## What v2 changes

2119 enters a bounded waiting state and clears both cached quote legs. A later current-session CASH-farm 2104 is necessary before new BID and ASK callbacks can be considered. Both legs must be observed again, real-time market-data type 1 must be present, and the original five-second freshness check still applies. Quote and farm state share a lock so that a callback cannot invalidate one leg halfway through the final sample.

Actual farm disconnection (2103), transport loss (1100 or 2110), data-lost reconnection (1101), and port reset (1300) end this capture without a live-quote claim. A later positive notification cannot heal a true disconnection inside the same capture. Foreign farms cannot authorize CASH quotes. The isolated CLI permits one cycle and a window of at most 35 seconds; the actual remote launch additionally imposed a 55-second process deadline.

The `QuoteWireGate` class is unchanged from the original. It permits only StartApi, real-time data mode, the exact EUR/CASH/IDEALPRO/USD market-data subscription, and cancellation of that same market-data subscription. It rejects order placement, trading-order cancellation, global cancellation, account queries and other instruments. No production service restart, recovery-file rewrite or original-history deletion is part of the diagnostic.

## What was observed

The original diagnostic returned `CASH_FARM_LOST` after 2.49 seconds, with no price callbacks. That result was initially interpreted too broadly. It does **not** establish a persistent broker outage; the mistaken interpretation is withdrawn and the original evidence is retained.

The v2 capture ran for 35.99 seconds. Its own trace contains 2104, then 2119, then a new 2104 about 3.035 seconds later. It subsequently received 23 price callbacks and 16 events with a valid pair. The final real-time BID and ASK were both newly observed, 613 milliseconds old at sampling. Each allowed wire operation occurred once and the order-send count was zero.

These were two separate real captures at different times, so they are not a paired broker-state experiment. The strongest operational evidence is the v2 trace itself: it waited through a 2119 transition and subsequently obtained fresh quotes. The result demonstrates that a separate research quote path was available at that time. It does not qualify a continuous label window, certify the production gateway, prove account NAV valuation time, or establish model improvement.

The code and private result hashes, reduced counts, and scope are in `RESULT.safe.json`. Account identifiers, order identifiers, prices, local host paths, credentials, original model data and raw financial observations are omitted from this public directory.

## Reproduce the offline checks

```sh
python -B research/source24_2119_diagnostic_20261202/test_probe_v2.py
```

The six checks verify the unchanged wire-gate syntax, the 2119-to-2104 transition, permanent failure after true disconnection, rejection of foreign farm notifications, removal of pre-transition quote legs, and rejection of mutation wire frames. They create no broker connections.

Real execution requires the existing local PAPER scope, a separate client ID, the installed IB SDK, and the explicit read-only research authorization. The live receipt is a transport diagnostic. A new data source requires its own provenance, causal timestamp and mature-label validation before it can become evaluation input.

## Source identities

- Original repository revision: `ffec655e69c610e0c4af41c00e3565e84edeb940`.
- Original file: `scripts/hepta_fx_readonly_probe.py`.
- Original SHA256: `efe957fe6a12f0d4d459286da9d78f12ca35eb39e0e5cc034f357a899948ee07`.
- v2 SHA256: `a77361551b500a55c96503b50dd42028c974722dca1df3f1f40044d43ecc33a2`.
- Official semantic reference: [IBKR Error Codes](https://www.interactivebrokers.com/docs/tws-api/doc/error/codes), accessed 2026-12-02 UTC.
