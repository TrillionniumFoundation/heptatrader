#!/usr/bin/env python3
"""Strictly read-only, isolated IB PAPER EUR/USD quote transport probe.

No NAV publication, order API, account subscription, account values, or
production service control. All outbound SDK messages are exact allowlisted.
This diagnoses market-data transport; it NEVER certifies a Broker NAV mark.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from pathlib import Path
import sys
import threading
import time

REQUEST_ID = 4
INSTRUMENT = "EUR|CASH|IDEALPRO|USD"
PINNED_MARKET_DATA_WIRE = [
    "1", "11", str(REQUEST_ID), "0", "EUR", "CASH", "", "0.0",
    "", "", "IDEALPRO", "", "USD", "", "", "0", "", "0", "0",
]


class ProbeViolation(Exception):
    pass


class QuoteWireGate:
    """No account, position, order, or generic instrument API send exists."""
    def __init__(self, client_id: int):
        if type(client_id) is not int or not 1 <= client_id < 2**31:
            raise ProbeViolation("PROBE_CLIENT_ID_INVALID")
        self.client_id = client_id
        self.started = False
        self.subscribed = False
        self.cancelled = False
        self.counts: dict[str, int] = {}

    def check(self, message: str) -> None:
        if not isinstance(message, str) or not message.endswith("\0"):
            raise ProbeViolation("PROBE_SEND_FORMAT_INVALID")
        fields = message.rstrip("\0").split("\0")
        opcode = fields[0]
        if opcode == "71":
            allowed = (not self.started and fields == [
                "71", "2", str(self.client_id)])
            if allowed:
                self.started = True
        elif opcode == "59":
            allowed = self.started and fields == ["59", "1", "1"]
        elif opcode == "1":
            allowed = self.started and not self.subscribed and (
                fields == PINNED_MARKET_DATA_WIRE)
            if allowed:
                self.subscribed = True
        elif opcode == "2":
            allowed = (self.subscribed and not self.cancelled and
                       fields == ["2", "2", str(REQUEST_ID)])
            if allowed:
                self.cancelled = True
        else:
            allowed = False
        if not allowed:
            raise ProbeViolation("PROBE_MUTATION_OR_FOREIGN_SEND_DENIED")
        self.counts[opcode] = self.counts.get(opcode, 0) + 1


class LiveQuoteState:
    """No cache across sessions; require two independently observed live legs."""
    def __init__(self):
        self.data_type: int | None = None
        self.bid: tuple[float, int] | None = None
        self.ask: tuple[float, int] | None = None
        self.tick_count = 0
        self.invalid_tick_count = 0
        self.tick_fields: dict[int, int] = {}
        self.valid_pair_tick_events = 0
        self.last_valid_pair_at_ms: int | None = None

    def invalidate_legs(self) -> None:
        # A connection-state message is never a fresh quote. Both legs must
        # be observed anew after the next positive current-session 2104.
        self.bid = None
        self.ask = None

    def market_type(self, value: int) -> None:
        self.data_type = value
        if value != 1:
            self.bid = None
            self.ask = None

    def price(self, field: int, value: float, at_ms: int) -> None:
        self.tick_count += 1
        self.tick_fields[field] = self.tick_fields.get(field, 0) + 1
        if (self.data_type != 1 or field not in (1, 2) or
                not isinstance(value, (int, float)) or
                not math.isfinite(value) or value <= 0 or
                type(at_ms) is not int or at_ms <= 0):
            self.invalid_tick_count += 1
            return
        if field == 1:
            self.bid = (float(value), at_ms)
        else:
            self.ask = (float(value), at_ms)
        if self.evidence(at_ms) is not None:
            self.valid_pair_tick_events += 1
            self.last_valid_pair_at_ms = at_ms

    def leg_ages(self, now_ms: int) -> dict:
        return {
            "bid_age_ms": now_ms - self.bid[1] if self.bid else None,
            "ask_age_ms": now_ms - self.ask[1] if self.ask else None,
        }

    def evidence(self, now_ms: int, max_age_ms: int = 5000) -> dict | None:
        if self.data_type != 1 or self.bid is None or self.ask is None:
            return None
        (bid, bid_at), (ask, ask_at) = self.bid, self.ask
        if (ask < bid or any(now_ms < at or now_ms - at > max_age_ms
                             for at in (bid_at, ask_at))):
            return None
        return {
            "bid": format(bid, ".17g"), "ask": format(ask, ".17g"),
            "bid_callback_at_ms": bid_at, "ask_callback_at_ms": ask_at,
            "oldest_leg_age_ms": max(now_ms - bid_at, now_ms - ask_at),
            "broker_valuation_time_proven": False,
        }


class CashFarmLease:
    """Only a scoped current-session CASH-farm 2104 opens the quote probe."""
    def __init__(self):
        self.ready = threading.Event()
        self.farm_id: str | None = None
        self.ready_since = 0.0
        self.phase = "UNATTESTED"
        self.hard_failure = None
        self.generation = 0
        self.transitions = []

    def observe(self, code: int, message: str) -> None:
        farm = message.rsplit(":", 1)[-1].strip().lower()
        # IBKR's official codes distinguish connecting (2119), disconnected
        # (2103) and lost transport (1100). This isolated diagnostic waits for
        # a connecting farm; no production guard or quote TTL changes.
        if code in (1100, 1101, 1300, 2110):
            self.phase = "TRANSPORT_OR_DATA_LOST"
            self.hard_failure = "IB_CONNECTION_OR_DATA_LOST_" + str(code)
            self.ready.clear()
            self.ready_since = 0.0
        elif farm not in ("cashfarm", "hfarm"):
            return
        elif self.hard_failure is not None:
            return  # A true disconnect cannot be healed inside this capture.
        elif code == 2104:
            self.farm_id = farm
            self.ready_since = time.monotonic()
            self.ready.set()
            self.phase = "READY"
        elif code == 2119:
            self.farm_id = farm
            self.ready.clear()
            self.ready_since = 0.0
            self.phase = "CONNECTING"
        elif code == 2103:
            self.farm_id = farm
            self.ready.clear()
            self.ready_since = 0.0
            self.phase = "DISCONNECTED"
            self.hard_failure = "CASH_FARM_DISCONNECTED_2103"
        else:
            return
        self.generation += 1
        if len(self.transitions) < 64:
            self.transitions.append({"code": code, "phase": self.phase,
                "farm": farm if farm in ("cashfarm", "hfarm") else None,
                "at_ms": time.time_ns() // 1_000_000,
                "generation": self.generation})

    def wait_stable(self, stable_sec: float, timeout_sec: float) -> bool:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            if self.hard_failure is not None:
                return False
            if self.ready.is_set() and time.monotonic() - self.ready_since >= stable_sec:
                return True
            time.sleep(0.02)
        return False


def read_sdk(path: Path):
    path = path.resolve(strict=True)
    if not (path / "ibapi/client.py").is_file():
        raise ProbeViolation("IB_SDK_NOT_FOUND")
    sys.path.insert(0, str(path))
    from ibapi.client import EClient
    from ibapi.wrapper import EWrapper
    from ibapi.contract import Contract
    return EClient, EWrapper, Contract


def capture_one(client_id: int, sdk: Path, window_sec: float = 8.0,
                handshake_sec: float = 8.0, farm_stability_sec: float = 0.5, observer=None) -> dict:
    EClient, EWrapper, Contract = read_sdk(sdk)
    gate = QuoteWireGate(client_id)
    quotes = LiveQuoteState()
    farm = CashFarmLease()
    state_lock = threading.RLock()
    errors: list[dict] = []
    ready = threading.Event()

    class QuoteReader(EWrapper, EClient):
        def __init__(self):
            EClient.__init__(self, self)
            self.lost = False
            self.ignored_unattested_price_callbacks = 0

        def sendMsg(self, message):
            gate.check(message)
            if observer is not None:
                observer.event("WIRE_SEND", {"fields": message.split("\0")})
            return EClient.sendMsg(self, message)

        def nextValidId(self, value):
            if observer is not None:
                observer.event("NEXT_VALID_ID", {"value": value})
            ready.set()

        def managedAccounts(self, accounts):
            if observer is not None:
                observer.accounts(accounts)

        def tickSize(self, request_id, field, size):
            if observer is not None:
                observer.event("TICK_SIZE", {"request_id": request_id, "field": field, "value": str(size)})

        def tickString(self, request_id, field, value):
            if observer is not None:
                observer.event("TICK_STRING", {"request_id": request_id, "field": field, "value": value})

        def tickGeneric(self, request_id, field, value):
            if observer is not None:
                observer.event("TICK_GENERIC", {"request_id": request_id, "field": field, "value": repr(value)})

        def tickReqParams(self, request_id, min_tick, exchange, permissions):
            if observer is not None:
                observer.event("TICK_REQUEST_PARAMETERS", {"request_id": request_id, "min_tick": repr(min_tick), "exchange": exchange, "permissions": permissions})

        def tickSnapshotEnd(self, request_id):
            if observer is not None:
                observer.event("TICK_SNAPSHOT_END", {"request_id": request_id})

        def error(self, request_id, code, message, *args):
            with state_lock:
                if observer is not None:
                    observer.event("ERROR_CALLBACK", {"request_id": request_id, "code": code, "message": message, "extra": [str(x) for x in args]})
                if request_id == -1:
                    before = farm.generation
                    farm.observe(code, message)
                    if farm.generation != before:
                        quotes.invalidate_legs()
                        if observer is not None:
                            observer.event("FARM_STATE", {"generation": farm.generation, "phase": farm.phase, "farm": farm.farm_id, "hard_failure": farm.hard_failure})
                if len(errors) < 32:
                    errors.append({"request_id": request_id, "code": code,
                                   "at_ms": time.time_ns() // 1_000_000})

        def marketDataType(self, request_id, data_type):
            with state_lock:
                if observer is not None:
                    observer.event("MARKET_DATA_TYPE", {"request_id": request_id, "value": data_type})
                if request_id == REQUEST_ID:
                    quotes.market_type(data_type)

        def tickPrice(self, request_id, field, price, attrib):
            with state_lock:
                at_ms = time.time_ns() // 1_000_000
                if observer is not None:
                    observer.event("TICK_PRICE", {"request_id": request_id, "field": field, "value": repr(price), "callback_at_ms": at_ms, "attrib": {k: bool(getattr(attrib,k,False)) for k in ("canAutoExecute", "pastLimit", "preOpen")}})
                if request_id == REQUEST_ID:
                    if farm.ready.is_set() and farm.hard_failure is None:
                        quotes.price(field, price, at_ms)
                    else:
                        self.ignored_unattested_price_callbacks += 1

        def connectionClosed(self):
            self.lost = True
            if observer is not None:
                observer.event("CONNECTION_CLOSED", {})

        def placeOrder(self, *args, **kwargs):
            raise ProbeViolation("PROBE_ORDER_FORBIDDEN")

        def cancelOrder(self, *args, **kwargs):
            raise ProbeViolation("PROBE_ORDER_FORBIDDEN")

        def reqGlobalCancel(self, *args, **kwargs):
            raise ProbeViolation("PROBE_ORDER_FORBIDDEN")

    client = QuoteReader()
    worker = None
    result = {
        "schema": "heptatrader.fx-read-only-broker-probe.v2",
        "connecting_does_not_imply_disconnected": True,
        "fresh_leg_fence_after_farm_change": True,
        "source_semantics_url": "https://www.interactivebrokers.com/docs/tws-api/doc/error/codes",
        "status": "UNAVAILABLE", "read_only": True,
        "mutation_authorized": False, "same_broker_valuation_time_proven": False,
        "instrument": INSTRUMENT, "quote_source": "IB_API_LIVE_BID_ASK",
    }
    try:
        client.connect("127.0.0.1", 4002, client_id)
        worker = threading.Thread(target=client.run, daemon=True)
        worker.start()
        if not ready.wait(handshake_sec):
            result["status"] = "HANDSHAKE_TIMEOUT"
        elif not farm.wait_stable(farm_stability_sec, handshake_sec):
            result["status"] = (farm.hard_failure or
                ("WAITING_FOR_FARM_TIMEOUT" if farm.phase == "CONNECTING"
                 else "CASH_FARM_UNATTESTED"))
        elif client.lost or not client.isConnected() or not farm.ready.is_set():
            result["status"] = "CONNECTION_LOST"
        else:
            contract = Contract()
            contract.symbol = "EUR"
            contract.secType = "CASH"
            contract.exchange = "IDEALPRO"
            contract.currency = "USD"
            # Read-only request after the scoped farm witness stabilizes.
            # A 2104 acknowledgment itself never becomes a quote.
            client.reqMarketDataType(1)
            client.reqMktData(REQUEST_ID, contract, "", False, False, [])
            deadline = time.monotonic() + window_sec
            if observer is not None:
                deadline = min(deadline, observer.deadline)
            while time.monotonic() < deadline:
                if client.lost or not client.isConnected() or farm.hard_failure is not None:
                    break
                if observer is not None:
                    if not worker.is_alive():
                        raise ValueError("RESEARCH_READER_THREAD_EXITED")
                    with state_lock:
                        observer.pulse(quotes, farm)
                # CONNECTING is a bounded waiting state, never admission.
                # No resubscription, reconnect or order operation is issued.
                time.sleep(max(0.0, min(0.1, deadline - time.monotonic())))
            if observer is not None:
                result["research_loop_reached_deadline"] = time.monotonic() >= deadline
            with state_lock:
                farm_stable = (farm.ready.is_set() and farm.hard_failure is None and
                    time.monotonic() - farm.ready_since >= farm_stability_sec)
                result["quote_sample_at_ms"] = time.time_ns() // 1_000_000
                result["quote_sample_farm_generation"] = farm.generation
                result["live_quote"] = (quotes.evidence(result["quote_sample_at_ms"])
                                         if farm_stable else None)
                result["status"] = ("CONNECTION_LOST" if client.lost or not client.isConnected()
                                    else farm.hard_failure if farm.hard_failure is not None
                                    else "WAITING_FOR_FARM_TIMEOUT" if not farm_stable
                                    else "LIVE_BID_ASK" if result["live_quote"] is not None
                                    else "NO_LIVE_BID_ASK")
                if result["status"] != "LIVE_BID_ASK":
                    result["live_quote"] = None
    except (OSError, ValueError, ProbeViolation) as error:
        result["status"] = ("PROBE_UNSAFE_SEND" if isinstance(error, ProbeViolation)
                            else "PROBE_TRANSPORT_FAILURE")
        result["failure_type"] = type(error).__name__
    finally:
        try:
            if client.isConnected() and gate.subscribed and not gate.cancelled:
                client.cancelMktData(REQUEST_ID)
        except Exception:
            result["cancel_error"] = "PROBE_CANCEL_FAILED"
        try:
            client.disconnect()
        except Exception:
            result["disconnect_error"] = "PROBE_DISCONNECT_FAILED"
        if worker is not None:
            worker.join(2)
        with state_lock:
            if result["status"] == "LIVE_BID_ASK" and (
                farm.hard_failure is not None or not farm.ready.is_set() or
                farm.generation != result.get("quote_sample_farm_generation") or
                quotes.data_type != 1):
                result["status"] = "FARM_OR_TYPE_CHANGED_AFTER_SAMPLE"
                result["live_quote"] = None
        result["cash_farm_attested_at_end"] = farm.ready.is_set()
        result["cash_farm_phase_at_end"] = farm.phase
        result["cash_farm_hard_failure"] = farm.hard_failure
        result["farm_transitions"] = farm.transitions
        result["ignored_unattested_price_callbacks"] = client.ignored_unattested_price_callbacks
        result["cash_farm_id"] = farm.farm_id
        result["market_data_type"] = quotes.data_type
        result["tick_callbacks"] = quotes.tick_count
        result["tick_field_counts"] = quotes.tick_fields
        result["invalid_tick_callbacks"] = quotes.invalid_tick_count
        result["valid_pair_tick_events"] = quotes.valid_pair_tick_events
        result["last_valid_pair_at_ms"] = quotes.last_valid_pair_at_ms
        result["leg_ages_at_end_ms"] = quotes.leg_ages(
            time.time_ns() // 1_000_000)
        result["error_codes"] = errors
        result["allowed_send_counts"] = gate.counts
        if observer is not None:
            result["research_protocol_sha256"] = observer.protocol_sha256
            result["research_callback_log_failure"] = observer.failed
        result["order_send_count"] = 0  # wire allowlist denies every order opcode
        if result.get("cancel_error"):
            result["status"] = "PROBE_CANCEL_FAILED"
    return result


def validate_isolated_client_id(client_id: int, home: Path) -> None:
    """Never share a client ID with a live trader or account observer.

    This intentionally requires the local immutable PAPER period/config to
    exist. A missing or malformed safety witness is a hard refusal.
    """
    if type(client_id) is not int or not 20000 <= client_id <= 30000:
        raise ProbeViolation("PROBE_CLIENT_ID_OUTSIDE_ISOLATED_RANGE")
    try:
        config = json.loads((home / ".config/heptatrader/account-observer.json").read_text())
        period = json.loads((home / ".config/heptatrader/pnl-period.json").read_text())
        assert period["schema"] == "heptatrader.pnl-period.v1"
        assert config["schema"] == "heptatrader.account-observer-config.v1"
        owners = {config["client_id"]}
        owners.update(v["broker_client_id"] for v in period["instruments"].values())
        if client_id in owners:
            raise ProbeViolation("PROBE_CLIENT_COLLIDES_WITH_RUNNING_OWNER")
        if any(type(i) is not int for i in owners):
            raise ProbeViolation("PROBE_OWNER_ID_INVALID")
    except (OSError, ValueError, KeyError, TypeError, AssertionError) as error:
        raise ProbeViolation("PROBE_OWNER_FENCE_UNAVAILABLE") from error


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--client-id", type=int, required=True)
    ap.add_argument("--sdk", type=Path, required=True)
    ap.add_argument("--window-sec", type=float, default=8)
    ap.add_argument("--cycles", type=int, default=1)
    ap.add_argument("--reconnect-delay-sec", type=float, default=12)
    args = ap.parse_args(argv)
    if args.cycles != 1 or not 1 <= args.window_sec <= 35:
        ap.error("one diagnostic cycle and window-sec 1..35 required")
    if not 10 <= args.reconnect_delay_sec <= 120:
        ap.error("reconnect-delay-sec 10..120 required")
    try:
        validate_isolated_client_id(args.client_id, Path.home())
    except ProbeViolation as error:
        ap.error(str(error))
    logging.disable(logging.CRITICAL)
    result = []
    for i in range(args.cycles):
        if i:
            time.sleep(args.reconnect_delay_sec)
        record = capture_one(args.client_id, args.sdk, args.window_sec)
        record["cycle"] = i + 1
        result.append(record)
        print(json.dumps(record, sort_keys=True), flush=True)
    return 0 if all(r["status"] == "LIVE_BID_ASK" for r in result) else 2


if __name__ == "__main__":
    raise SystemExit(main())
