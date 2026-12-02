#!/usr/bin/env python3
"""Verify fixed DIRECT_IB_RESEARCH segments and replay pinned row mathematics.

No sockets, broker API, production paths, optimizer, model or promotion action.
This accepts a distinct research source and never forges REAL_PAPER_RUNTIME.
"""
from __future__ import annotations

import argparse
import ast
from bisect import bisect_left, bisect_right
from collections import Counter
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import time
import types

SCHEMA = 'heptatrader.direct-ib-research-events.v1'
PROTOCOL_SHA = 'e6a4b97a8ae729b1dab7a46afb57de3ac76d43dcc6d09cb00feefcfe8567afc9'
SOURCE_PINS = {
    'data.py': '4872d45df535f787fbc92dfb6af0df5e5bb7570dd2bc636a6ed9dae7da172f9e',
    'laya_cell/resident_data.py': 'b39fd1470c56f53f6753f5fcd22f3de2f6ce678aa4b052319e5cae9fa1fba5c1',
    'laya_cell/dataset.py': 'bdc75bbfbe2b6d6ff674d36b86ddc5502f263cb5cca7ba3f01fb9cb878fea22b',
    'laya_cell/source_readiness.py': '30c2fddec8277c552cdccd63ce41f9ad09fdefd9084a68855d639bf129b552bf',
    'laya_cell/integrity.py': '85b038abf31b281a6972d48ac2ed96c2124353f47c17316dcdb10b331de01694',
}
MAX_FILE = 16 * 1024 * 1024
MAX_RECORD = 8192
KINDS = {'HEADER', 'END', 'WIRE_SEND', 'NEXT_VALID_ID', 'MANAGED_ACCOUNTS_CALLBACK',
         'TICK_SIZE', 'TICK_STRING', 'TICK_GENERIC', 'TICK_REQUEST_PARAMETERS',
         'TICK_SNAPSHOT_END', 'ERROR_CALLBACK', 'FARM_STATE', 'MARKET_DATA_TYPE',
         'TICK_PRICE', 'CONNECTION_CLOSED', 'QUOTE_SAMPLE', 'HEARTBEAT'}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def strict_json(raw):
    def unique(items):
        result = {}
        for key, value in items:
            require(key not in result, 'DUPLICATE_JSON_KEY')
            result[key] = value
        return result
    def invalid(_):
        raise ValueError('NONFINITE_JSON')
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def pinned_read(path, maximum=MAX_FILE):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_size <= maximum,
                'SOURCE_FILE_BOUND')
        chunks = []
        remaining = before.st_size
        while remaining:
            part = os.read(fd, min(remaining, 65536))
            require(bool(part), 'SOURCE_SHORT_READ')
            chunks.append(part)
            remaining -= len(part)
        after = os.fstat(fd)
        require((before.st_ino, before.st_size, before.st_mtime_ns) ==
                (after.st_ino, after.st_size, after.st_mtime_ns), 'SOURCE_CHANGED')
        return b''.join(chunks)
    finally:
        os.close(fd)


def load_definitions(source, filename, names, namespace):
    """Select unchanged AST definitions; never execute a module's service CLI."""
    tree = ast.parse(source, filename)
    chosen = []
    found = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            defined = {node.name}
        elif isinstance(node, ast.Assign):
            defined = {target.id for target in node.targets if isinstance(target, ast.Name)}
        else:
            continue
        if defined & set(names):
            require(defined <= set(names), 'PARTIAL_MULTI_ASSIGNMENT_REFUSED')
            chosen.append(node)
            found.update(defined)
    require(found == set(names), 'MISSING_PINNED_DEFINITION:' + str(set(names) - found))
    exec(compile(ast.Module(body=chosen, type_ignores=[]), filename, 'exec'), namespace)
    return namespace


class OriginalMath:
    def __init__(self, source_root):
        sources = {}
        for name, expected in SOURCE_PINS.items():
            raw = pinned_read(source_root / name, 65536)
            require(sha(raw) == expected, 'ORIGINAL_SOURCE_PIN:' + name)
            sources[name] = raw.decode()
        common = {'json': json, 'hashlib': hashlib, 'math': math, 'Decimal': Decimal,
                  'bisect_left': bisect_left, 'bisect_right': bisect_right,
                  'Counter': Counter, 'time': time, 'Path': Path}
        data = load_definitions(sources['data.py'], 'pinned/data.py', {
            'HORIZONS', 'MAX_GAP_MS', 'TTL_MS', 'FEATURE_VERSION', 'canonical',
            'digest', 'features', 'sample_identity', 'observed_receipt',
            'describe_sample', 'make_sample', 'label'}, dict(common))
        integrity = load_definitions(sources['laya_cell/integrity.py'],
            'pinned/integrity.py', {'ContractError', 'canonical', 'digest'}, dict(common))
        dataset = load_definitions(sources['laya_cell/dataset.py'], 'pinned/dataset.py', {
            'HORIZONS', 'CAUSAL_STATE_FIELDS', 'BIN_EDGES_BPS', 'BIN_TEXT',
            'finite', 'integer', 'causal_state', 'question', 'teacher_bins',
            'rows_for_training'}, {**common, **{k: integrity[k] for k in
            ('ContractError', 'canonical', 'digest')}})
        resident = load_definitions(sources['laya_cell/resident_data.py'],
            'pinned/resident_data.py', {'contiguous_history'}, dict(common))
        self.data = types.SimpleNamespace(**data)
        self.dataset = types.SimpleNamespace(**dataset)
        self.history = resident['contiguous_history']
        self.ContractError = integrity['ContractError']
        ready = load_definitions(sources['laya_cell/source_readiness.py'],
            'pinned/source_readiness.py', {'RULE', 'probe', 'probe_starts',
            'readiness_cutoff_ms', 'assess'}, {**common, 'digest': integrity['digest'],
            'ContractError': self.ContractError, 'forecast_input': self.forecast})
        self.ready = types.SimpleNamespace(**ready)
        # The original production admission guard remains intact.
        try:
            self.dataset.rows_for_training({'schema': 'heptatrader.neuron-dataset.v1',
                'source_kind': 'DIRECT_IB_RESEARCH'}, {})
        except self.ContractError as error:
            require(str(error) == 'REAL_PAPER_DATASET_REQUIRED', 'ADMISSION_GUARD_CHANGED')
        else:
            raise ValueError('RESEARCH_UNEXPECTEDLY_ADMITTED_TO_PRODUCTION')

    def forecast(self, config, quotes, now_ms):
        # Original forecast_input equations, with an explicitly distinct scope.
        history, reset = self.history(quotes, now_ms)
        history = [{**q, 'bid': float(q['bid']), 'ask': float(q['ask'])} for q in history]
        if len(history) < 6:
            raise self.ContractError('INSUFFICIENT_CONTIGUOUS_INPUT_HISTORY')
        if not 0 <= now_ms - history[-1]['t'] <= 5000:
            raise self.ContractError('CURRENT_SHADOW_INPUT_NOT_FRESH')
        if any(b['t'] - a['t'] > 30000 for a, b in zip(history, history[1:])):
            raise self.ContractError('SHADOW_HISTORY_GAP')
        sample = self.data.make_sample(history, now_ms, config['research_scope'],
                                       'CAUSAL_QUOTE_WINDOW')
        sample['contiguous_history_reset_at_gap'] = reset
        sample['history_selection_version'] = 'CONTIGUOUS_SELECTED_SUFFIX_V2'
        return sample, {'state': self.dataset.causal_state(sample, 'EUR.USD', 300),
                        'question': self.dataset.question(300)}


class CallbackReplay:
    """Independent offline replay of the actual send and callback state machine."""
    def __init__(self, protocol):
        self.protocol = protocol
        self.phase = 'UNATTESTED'
        self.generation = 0
        self.farm = None
        self.hard_failure = None
        self.ready_at = None
        self.pending_farm = None
        self.account = False
        self.data_type = None
        self.bid = None
        self.ask = None
        self.last_sample_t = -1
        self.started = self.subscribed = self.cancelled = self.closed = False
        self.sends = Counter()
        self.counts = Counter()
        self.quote_exclusions = Counter()
        self.quotes = []

    def wire(self, fields):
        require(isinstance(fields, list) and fields and fields[-1] == '', 'WIRE_FORMAT')
        # Equivalent to message.rstrip(NUL).split(NUL), as in reviewed QuoteWireGate.
        f = fields.copy()
        while f and f[-1] == '':
            f.pop()
        op = f[0]
        if op == '71':
            allowed = not self.started and f == ['71', '2', str(self.protocol['client_id'])]
            self.started |= allowed
        elif op == '59':
            allowed = self.started and f == ['59', '1', '1']
        elif op == '1':
            allowed = self.started and not self.subscribed and f == [
                '1', '11', '4', '0', 'EUR', 'CASH', '', '0.0', '', '',
                'IDEALPRO', '', 'USD', '', '', '0', '', '0', '0']
            self.subscribed |= allowed
        elif op == '2':
            allowed = self.subscribed and not self.cancelled and f == ['2', '2', '4']
            self.cancelled |= allowed
        else:
            allowed = False
        require(allowed, 'WIRE_ORDER_OR_FOREIGN_OPERATION')
        self.sends[op] += 1

    def error(self, data, at):
        if data['request_id'] != -1:
            return
        code = data['code']
        farm = data['message'].rsplit(':', 1)[-1].strip().lower()
        if code in (1100, 1101, 1300, 2110):
            self.phase = 'TRANSPORT_OR_DATA_LOST'
            self.hard_failure = 'IB_CONNECTION_OR_DATA_LOST_' + str(code)
        elif farm not in ('cashfarm', 'hfarm') or self.hard_failure is not None:
            return
        elif code == 2104:
            self.farm, self.phase = farm, 'READY'
        elif code == 2119:
            self.farm, self.phase = farm, 'CONNECTING'
        elif code == 2103:
            self.farm, self.phase = farm, 'DISCONNECTED'
            self.hard_failure = 'CASH_FARM_DISCONNECTED_2103'
        else:
            return
        require(self.pending_farm is None, 'MISSING_FARM_STATE_RECORD')
        self.generation += 1
        self.bid = self.ask = None
        self.ready_at = None
        self.pending_farm = {'generation': self.generation, 'phase': self.phase,
            'farm': self.farm, 'hard_failure': self.hard_failure}

    def consume(self, row, cutoff):
        kind, data, at = row['kind'], row['data'], row['at_ms']
        require(kind in KINDS, 'UNKNOWN_EVENT_KIND')
        self.counts[kind] += 1
        if kind == 'WIRE_SEND':
            self.wire(data['fields'])
        elif kind == 'MANAGED_ACCOUNTS_CALLBACK':
            names = set(data['accounts'])
            exact = len(names) == 1 and sha(next(iter(names)).encode()) == self.protocol['period_account_sha256']
            require(exact and data['exact_period_account_match'] is True, 'ACCOUNT_IDENTITY')
            self.account = True
        elif kind == 'ERROR_CALLBACK':
            self.error(data, at)
        elif kind == 'FARM_STATE':
            require(self.pending_farm is not None and data == self.pending_farm, 'FARM_REPLAY_MISMATCH')
            self.pending_farm = None
            if self.phase == 'READY':
                self.ready_at = at
        elif kind == 'MARKET_DATA_TYPE' and data['request_id'] == 4:
            self.data_type = data['value']
            if self.data_type != 1:
                self.bid = self.ask = None
        elif kind == 'TICK_PRICE' and data['request_id'] == 4:
            stamp = data['callback_at_ms']
            require(type(stamp) is int and 0 < stamp <= at, 'CALLBACK_CLOCK')
            value = float(data['value'])
            if (self.phase == 'READY' and self.hard_failure is None and self.data_type == 1
                and data['field'] in (1, 2) and math.isfinite(value) and value > 0):
                pair = (format(value, '.17g'), stamp)
                if data['field'] == 1:
                    self.bid = pair
                else:
                    self.ask = pair
        elif kind == 'CONNECTION_CLOSED':
            self.closed = True
        elif kind == 'QUOTE_SAMPLE':
            require(self.pending_farm is None and self.phase == 'READY' and
                    self.hard_failure is None and self.ready_at is not None,
                    'QUOTE_WITHOUT_CURRENT_FARM')
            require(not self.closed and self.subscribed and not self.cancelled and
                    self.account and self.data_type == 1 and self.bid and self.ask,
                    'QUOTE_WITHOUT_CURRENT_LEGS')
            require(data['source'] == 'DIRECT_IB_RESEARCH' and data['production_admitted'] is False
                    and data['market_data_type'] == 1 and data['exact_period_account_match'] is True,
                    'QUOTE_SOURCE_CLAIM')
            require(data['farm_generation'] == self.generation and data['farm'] == self.farm,
                    'QUOTE_FARM_IDENTITY')
            require((data['bid'], data['bid_callback_at_ms']) == self.bid and
                    (data['ask'], data['ask_callback_at_ms']) == self.ask, 'QUOTE_NOT_RAW_TICK_PAIR')
            require(data['broker_valuation_time_proven'] is False, 'BROKER_CLOCK_UNPROVEN')
            t = max(self.bid[1], self.ask[1])
            require(type(data['t']) is int and data['t'] == t and self.last_sample_t < t <= at
                    and data['known_at_ms'] == at, 'QUOTE_IDENTITY_CLOCK')
            self.last_sample_t = t
            check_at = min(self.bid[1], self.ask[1]) + data['oldest_leg_age_ms']
            require(t <= check_at <= at and 0 <= data['oldest_leg_age_ms'] < 5000,
                    'QUOTE_CAPTURE_FRESHNESS_CLAIM')
            require(0 < Decimal(data['bid']) <= Decimal(data['ask']), 'QUOTE_PRICE_ORDER')
            # Conservative at-record and wall-clock stability checks supplement
            # the pinned collector's monotonic stability gate; they are not an
            # authenticated exchange-time or host-clock proof.
            if at - min(self.bid[1], self.ask[1]) >= 5000:
                self.quote_exclusions['LEG_BECAME_STALE_BEFORE_RECORD'] += 1
                return
            if check_at - self.ready_at < 500:
                self.quote_exclusions['WALL_STABILITY_LOWER_BOUND_UNRESOLVED'] += 1
                return
            if at <= cutoff:
                self.quotes.append({'t': t, 'bid': float(data['bid']), 'ask': float(data['ask']),
                    'mid': float((Decimal(data['bid']) + Decimal(data['ask'])) / 2),
                    'known_at_ms': at, 'receipt': row['sha256']})


def verify_segments(root, count, expected_protocol=PROTOCOL_SHA):
    require(type(count) is int and 1 <= count <= 3, 'SEGMENT_COUNT')
    protocol_raw = pinned_read(root / 'protocol.json', 65536)
    protocol = strict_json(protocol_raw)
    require(sha(canonical(protocol)) == expected_protocol, 'PROTOCOL_PIN')
    require(protocol['source'] == 'DIRECT_IB_RESEARCH' and
            protocol['execution_domain'] == 'PAPER' and protocol['instrument'] == 'EUR.USD'
            and protocol['total_seconds'] == 2700 and protocol['segments'] == 3
            and protocol['segment_seconds'] == 900 and protocol['segment_max_bytes'] == MAX_FILE
            and protocol['order_operations_allowed'] == []
            and protocol['production_input_admitted'] is False, 'PROTOCOL_CONTRACT')
    replay = CallbackReplay(protocol)
    pins = []
    previous_file = None
    previous_at = -1
    first_start = cutoff = None
    for index in range(count):
        path = root / f'segment-{index:02d}.jsonl'
        raw = pinned_read(path)
        receipt_raw = pinned_read(root / f'segment-{index:02d}.receipt.json', 65536)
        receipt = strict_json(receipt_raw)
        require(receipt['sha256'] == sha(raw) and receipt['bytes'] == len(raw)
                and receipt['stream_digest_matches_file'] is True and receipt['index'] == index,
                'SEGMENT_FILE_PIN')
        required_reason = ('PREDECLARED_SEGMENT_BOUNDARY_SESSION_CONTINUES' if index < 2
                           else 'PLANNED_CAPTURE_COMPLETE')
        require(receipt['reason'] == required_reason, 'FIXED_SEGMENT_ENDED_EARLY')
        require(raw.endswith(b'\n'), 'UNCOMMITTED_SEGMENT_TAIL')
        lines = raw.splitlines(keepends=True)
        previous = '0' * 64
        counts = Counter()
        for sequence, line in enumerate(lines):
            require(len(line) <= MAX_RECORD, 'RECORD_BOUND')
            row = strict_json(line)
            require(canonical(row) + b'\n' == line, 'NONCANONICAL_RECORD')
            body = {k: v for k, v in row.items() if k != 'sha256'}
            require(row['schema'] == SCHEMA and row['sequence'] == sequence and
                    row['previous'] == previous and row['sha256'] == sha(canonical(body)),
                    'SEGMENT_HASH_CHAIN')
            require(type(row['at_ms']) is int and row['at_ms'] >= previous_at, 'RECORD_CLOCK_ORDER')
            previous_at, previous = row['at_ms'], row['sha256']
            counts[row['kind']] += 1
            if sequence == 0:
                header = row['data']
                require(row['kind'] == 'HEADER' and header['source'] == 'DIRECT_IB_RESEARCH'
                        and header['execution_domain'] == 'PAPER' and header['instrument'] == 'EUR.USD'
                        and header['protocol_sha256'] == expected_protocol
                        and header['period_sha256'] == protocol['period_sha256']
                        and header['segment_index'] == index
                        and header['previous_segment_file_sha256'] == previous_file
                        and header['production_admitted'] is False
                        and header['broker_timestamp_proven'] is False and header['order_sends'] == 0,
                        'SEGMENT_HEADER')
                if index == 0:
                    first_start = header['planned_from_ms']
                    cutoff = first_start + count * 900000
                require(header['planned_from_ms'] == first_start + index * 900000
                        and header['planned_to_ms'] == first_start + (index + 1) * 900000,
                        'PREDECLARED_SEGMENT_TIME')
            elif row['kind'] == 'HEADER':
                raise ValueError('SECOND_HEADER')
            if row['kind'] == 'END':
                require(sequence == len(lines) - 1 and row['data']['order_sends'] == 0
                        and row['data']['history_deleted'] is False
                        and row['data']['callback_log_failure'] is None, 'SEGMENT_END')
                require(row['data']['reason'] == receipt['reason'], 'SEGMENT_END_REASON')
            replay.consume(row, cutoff)
        require(lines and counts['HEADER'] == 1 and counts['END'] == 1
                and len(lines) == receipt['records'] and previous == receipt['chain_head']
                and dict(counts) == receipt['counts'] and receipt['protocol_sha256'] == expected_protocol,
                'SEGMENT_RECEIPT')
        previous_file = sha(raw)
        pins.append({'index': index, 'bytes': len(raw), 'sha256': previous_file,
                     'receipt_sha256': sha(receipt_raw), 'reason': receipt['reason'],
                     'boundary_observed_at_ms': previous_at,
                     'planned_to_ms': first_start + (index + 1) * 900000})
    require(replay.pending_farm is None, 'UNCOMMITTED_FARM_TRANSITION')
    require(replay.sends['71'] == 1 and replay.sends['59'] == 1 and replay.sends['1'] == 1,
            'EXPECTED_SINGLE_SUBSCRIPTION')
    return protocol, pins, replay, cutoff


def research_rows(math_source, quotes, scope, cutoff):
    times = [q['t'] for q in quotes]
    require(all(a < b for a, b in zip(times, times[1:])), 'QUOTE_ORDER')
    require(all(type(q['t']) is int and type(q['known_at_ms']) is int and
                0 < q['t'] <= q['known_at_ms'] <= cutoff for q in quotes),
            'QUOTE_NOT_KNOWABLE_AT_RESEARCH_CUTOFF')
    sampled = []
    for quote in quotes:
        if not sampled or quote['t'] - sampled[-1]['t'] >= 10000:
            sampled.append(quote)
    rows, samples, exclusions = [], [], Counter()
    for anchor in sampled:
        history, reset = math_source.history(quotes, anchor['known_at_ms'],
                                            end=bisect_right(times, anchor['t']))
        if len(history) < 6:
            exclusions['INSUFFICIENT_CONTIGUOUS_INPUT_HISTORY'] += 1
            continue
        sample = math_source.data.make_sample(history, anchor['known_at_ms'], scope,
                                             'CAUSAL_QUOTE_WINDOW')
        sample['history_selection_version'] = 'CONTIGUOUS_SELECTED_SUFFIX_V2'
        sample['contiguous_history_reset_at_gap'] = reset
        math_source.data.label(sample, quotes, times, cutoff)
        samples.append(sample)
        if sample['label_reasons'][0] != 'OBSERVED':
            exclusions[sample['label_reasons'][0]] += 1
            continue
        value, outcome = sample['targets'][0], sample['outcome_receipts'][0]
        require(anchor['t'] + 300000 <= cutoff and
                anchor['t'] <= sample['known_at_ms'] <= cutoff and
                anchor['t'] + 300000 <= outcome['observed_at_ms'] <= anchor['t'] + 305000
                and outcome['observed_at_ms'] <= outcome['available_at_ms'] <= cutoff,
                'PRIMARY_ROW_CAUSAL_CUTOFF')
        require(math.isfinite(value) and abs(value) <= 8 and
                value == outcome['target_scaled'], 'PRIMARY_ROW_VALUE')
        rows.append({'sample_id': sample['sample_id'], 'horizon_sec': 300,
            'anchor_ms': anchor['t'], 'state': math_source.dataset.causal_state(sample, 'EUR.USD', 300),
            'question': math_source.dataset.question(300),
            'target_class': bisect_right(math_source.dataset.BIN_EDGES_BPS, value * 100),
            'outcome_receipt_digest': math_source.data.digest(outcome), 'teacher_probs': None,
            'research_source_kind': 'DIRECT_IB_RESEARCH', 'production_admitted': False,
            'support_interval_ms': [history[0]['t'], outcome['available_at_ms']]})
    # Earliest-finish interval scheduling gives maximum cardinality for fixed
    # closed support intervals; sharing an endpoint does not count as disjoint.
    separated, previous_end = [], -1
    for row in sorted(rows, key=lambda r: (r['support_interval_ms'][1], r['anchor_ms'])):
        start, end = row['support_interval_ms']
        if start > previous_end:
            separated.append(row['sample_id'])
            previous_end = end
    return rows, samples, {'sampled_10s_anchors': len(sampled), 'mature_primary_rows': len(rows),
        'exclusions': dict(exclusions), 'maximum_disjoint_input_and_outcome_intervals': len(separated),
        'disjoint_sample_ids': separated, 'statistical_independence_proven': False,
        'minimum_new_rows_16_count_only': len(rows) >= 16, 'production_controller_gate_restored': False}


def evaluate(root, source_root, count, expected_protocol=PROTOCOL_SHA):
    protocol, pins, replay, cutoff = verify_segments(root, count, expected_protocol)
    math_source = OriginalMath(source_root)
    scope = 'DIRECT_IB_RESEARCH:' + expected_protocol + ':' + protocol['period_sha256'] + ':EUR.USD'
    rows, samples, quality = research_rows(math_source, replay.quotes, scope, cutoff)
    config = {'period_sha256': protocol['period_sha256'], 'research_scope': scope}
    assessment = math_source.ready.assess(config, cutoff,
        quote_loader=lambda _config, _cutoff: (replay.quotes, pins))
    assessment['schema'] = 'heptatrader.direct-ib-research-readiness-math.v1'
    assessment['original_math_state'] = assessment.pop('state')
    assessment['state'] = ('RESEARCH_COVERAGE_COMPLETE' if not assessment['reasons']
                            else 'RESEARCH_COVERAGE_INSUFFICIENT')
    assessment['source_kind'] = 'DIRECT_IB_RESEARCH'
    assessment['production_admitted'] = False
    gaps = [b['t'] - a['t'] for a, b in zip(replay.quotes, replay.quotes[1:])]
    dataset = {'schema': 'heptatrader.direct-ib-research-dataset.v1', 'source_kind': 'DIRECT_IB_RESEARCH',
        'instrument': 'EUR.USD', 'scope': scope, 'cutoff_ms': cutoff, 'protocol_sha256': expected_protocol,
        'source_segments': pins, 'quotes': replay.quotes, 'samples': samples, 'primary_rows': rows,
        'production_admitted': False, 'broker_exchange_timestamps_proven': False,
        'financial_profit_measured': False, 'independent_model_efficacy_samples': False}
    summary = {'schema': 'heptatrader.direct-ib-research-import-report.v1',
        'source_kind': 'DIRECT_IB_RESEARCH', 'protocol_sha256': expected_protocol,
        'segments_verified': count, 'source_segments': pins, 'cutoff_ms': cutoff,
        'original_source_sha256': SOURCE_PINS, 'unchanged_original_production_guard_refused_research': True,
        'raw_event_counts': dict(replay.counts), 'wire_counts': dict(replay.sends),
        'order_sends': 0, 'verified_quote_samples': len(replay.quotes),
        'quote_exclusions': dict(replay.quote_exclusions),
        'first_quote_t': replay.quotes[0]['t'] if replay.quotes else None,
        'last_quote_t': replay.quotes[-1]['t'] if replay.quotes else None,
        'max_quote_gap_ms': max(gaps) if gaps else None,
        'quote_gaps_above_30000ms': sum(g > 30000 for g in gaps),
        'quality': quality, 'source24_math': assessment, 'production_admitted': False,
        'financial_profit_measured': False, 'statistical_independence_proven': False}
    return dataset, summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--capture', type=Path, required=True)
    parser.add_argument('--original-source', type=Path, required=True)
    parser.add_argument('--segments', type=int, choices=(1, 2, 3), required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    dataset, summary = evaluate(args.capture, args.original_source, args.segments)
    args.output.mkdir(mode=0o700, parents=False, exist_ok=False)
    for name, value in [('research-dataset.json', dataset), ('import-report.json', summary)]:
        raw = canonical(value) + b'\n'
        fd = os.open(args.output / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    print(json.dumps({'output': str(args.output), 'segments_verified': args.segments,
        'dataset_sha256': sha(canonical(dataset) + b'\n'),
        'report_sha256': sha(canonical(summary) + b'\n'), 'quality': summary['quality'],
        'source24_usable': summary['source24_math']['usable'],
        'source24_reasons': summary['source24_math']['reasons']}, sort_keys=True))


if __name__ == '__main__':
    main()
