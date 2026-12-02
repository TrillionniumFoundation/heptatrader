#!/usr/bin/env python3
"""Synthetic unit fixtures only; no model, broker request or production input."""
from __future__ import annotations
import copy
from pathlib import Path
import tempfile
import unittest
from collections import Counter
from research_import import (CallbackReplay, OriginalMath, canonical, sha,
    research_rows, strict_json, verify_segments, SCHEMA, MAX_FILE)

HERE = Path(__file__).resolve().parent


def protocol():
    return {'source': 'DIRECT_IB_RESEARCH', 'execution_domain': 'PAPER',
        'instrument': 'EUR.USD', 'total_seconds': 2700, 'segments': 3,
        'segment_seconds': 900, 'segment_max_bytes': MAX_FILE,
        'order_operations_allowed': [], 'production_input_admitted': False,
        'client_id': 26828, 'period_account_sha256': sha(b'DU_SYNTHETIC_FIXTURE'),
        'period_sha256': '1' * 64}


def events():
    return [
        ('WIRE_SEND', 1100, {'fields': ['71', '2', '26828', '']}),
        ('MANAGED_ACCOUNTS_CALLBACK', 1101,
            {'accounts': ['DU_SYNTHETIC_FIXTURE'], 'exact_period_account_match': True}),
        ('ERROR_CALLBACK', 1102, {'request_id': -1, 'code': 2104,
            'message': 'Market data farm connection is OK:hfarm'}),
        ('FARM_STATE', 1102, {'generation': 1, 'phase': 'READY', 'farm': 'hfarm',
            'hard_failure': None}),
        ('WIRE_SEND', 1603, {'fields': ['59', '1', '1', '']}),
        ('WIRE_SEND', 1604, {'fields': ['1', '11', '4', '0', 'EUR', 'CASH', '', '0.0',
            '', '', 'IDEALPRO', '', 'USD', '', '', '0', '', '0', '0', '']}),
        ('MARKET_DATA_TYPE', 1605, {'request_id': 4, 'value': 1}),
        ('TICK_PRICE', 2000, {'request_id': 4, 'field': 1, 'value': '1.1',
            'callback_at_ms': 2000, 'attrib': {}}),
        ('TICK_PRICE', 2001, {'request_id': 4, 'field': 2, 'value': '1.1002',
            'callback_at_ms': 2001, 'attrib': {}}),
        ('QUOTE_SAMPLE', 2100, {'source': 'DIRECT_IB_RESEARCH',
            'production_admitted': False, 'market_data_type': 1,
            'exact_period_account_match': True, 'farm_generation': 1, 'farm': 'hfarm',
            'bid': format(1.1, '.17g'), 'ask': format(1.1002, '.17g'),
            'bid_callback_at_ms': 2000, 'ask_callback_at_ms': 2001,
            'oldest_leg_age_ms': 100, 'broker_valuation_time_proven': False,
            'known_at_ms': 2100, 't': 2001}),
    ]


def feed(replay, rows):
    for kind, at, data in rows:
        replay.consume({'kind': kind, 'at_ms': at, 'data': data, 'sha256': 'a' * 64}, 901000)


def fixture(root, change=None):
    p = protocol()
    psha = sha(canonical(p))
    (root / 'protocol.json').write_bytes(canonical(p) + b'\n')
    header = {'source': 'DIRECT_IB_RESEARCH', 'execution_domain': 'PAPER',
        'instrument': 'EUR.USD', 'protocol_sha256': psha, 'period_sha256': p['period_sha256'],
        'segment_index': 0, 'planned_from_ms': 1000, 'planned_to_ms': 901000,
        'previous_segment_file_sha256': None, 'production_admitted': False,
        'broker_timestamp_proven': False, 'order_sends': 0}
    sequence = [('HEADER', 1000, header)] + events() + [
        ('END', 901001, {'order_sends': 0, 'history_deleted': False,
            'callback_log_failure': None, 'reason': 'PREDECLARED_SEGMENT_BOUNDARY_SESSION_CONTINUES'})]
    if change:
        change(sequence)
    previous = '0' * 64
    lines = []
    counts = Counter()
    for i, (kind, at, data) in enumerate(sequence):
        body = {'schema': SCHEMA, 'sequence': i, 'previous': previous,
                'at_ms': at, 'kind': kind, 'data': data}
        previous = sha(canonical(body))
        lines.append(canonical({**body, 'sha256': previous}) + b'\n')
        counts[kind] += 1
    raw = b''.join(lines)
    (root / 'segment-00.jsonl').write_bytes(raw)
    receipt = {'sha256': sha(raw), 'bytes': len(raw), 'stream_digest_matches_file': True,
        'index': 0, 'reason': sequence[-1][2]['reason'], 'records': len(lines),
        'chain_head': previous, 'counts': dict(counts), 'protocol_sha256': psha}
    (root / 'segment-00.receipt.json').write_bytes(canonical(receipt) + b'\n')
    return psha


def quotes(last=1200000, removed=()):
    out = []
    for t in range(1000000, 1000000 + last + 1, 10000):
        if t in removed:
            continue
        mid = 1.1 + (t - 1000000) * 1e-11
        out.append({'t': t, 'known_at_ms': t + 100, 'mid': mid,
            'bid': mid - 0.00005, 'ask': mid + 0.00005, 'receipt': sha(str(t).encode())})
    return out


class ImportIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.math = OriginalMath(HERE / 'original_row_source')

    def test_full_hash_chain_and_callback_replay(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            pin = fixture(root)
            _, _, replay, cutoff = verify_segments(root, 1, pin)
            self.assertEqual(cutoff, 901000)
            self.assertEqual(len(replay.quotes), 1)
            self.assertEqual(replay.sends, {'71': 1, '59': 1, '1': 1})

    def test_rehashed_forged_sample_is_not_raw_callback(self):
        def change(sequence):
            for kind, _, data in sequence:
                if kind == 'QUOTE_SAMPLE':
                    data['bid'] = '1.09'
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            pin = fixture(root, change)
            with self.assertRaisesRegex(ValueError, 'QUOTE_NOT_RAW_TICK_PAIR'):
                verify_segments(root, 1, pin)

    def test_truncated_or_changed_segment_is_rejected(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            pin = fixture(root)
            path = root / 'segment-00.jsonl'
            path.write_bytes(path.read_bytes()[:-1])
            with self.assertRaisesRegex(ValueError, 'SEGMENT_FILE_PIN'):
                verify_segments(root, 1, pin)

    def test_failed_short_capture_cannot_be_presented_as_completed_segment(self):
        def change(sequence):
            sequence[-1][2]['reason'] = 'CAPTURE_ENDED_EARLY'
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            pin = fixture(root, change)
            with self.assertRaisesRegex(ValueError, 'FIXED_SEGMENT_ENDED_EARLY'):
                verify_segments(root, 1, pin)

    def test_2119_clears_both_old_legs_without_becoming_fatal(self):
        replay = CallbackReplay(protocol())
        feed(replay, events())
        feed(replay, [('ERROR_CALLBACK', 2200, {'request_id': -1, 'code': 2119,
            'message': 'Market data farm is connecting:cashfarm'}),
            ('FARM_STATE', 2200, {'generation': 2, 'phase': 'CONNECTING',
                'farm': 'cashfarm', 'hard_failure': None})])
        self.assertIsNone(replay.bid)
        self.assertIsNone(replay.ask)
        self.assertIsNone(replay.hard_failure)
        with self.assertRaisesRegex(ValueError, 'QUOTE_WITHOUT_CURRENT_FARM'):
            feed(replay, [events()[-1]])

    def test_2103_is_fatal_and_later_2104_cannot_heal(self):
        replay = CallbackReplay(protocol())
        feed(replay, events())
        feed(replay, [('ERROR_CALLBACK', 2200, {'request_id': -1, 'code': 2103,
            'message': 'Market data farm is disconnected:cashfarm'}),
            ('FARM_STATE', 2200, {'generation': 2, 'phase': 'DISCONNECTED',
                'farm': 'cashfarm', 'hard_failure': 'CASH_FARM_DISCONNECTED_2103'}),
            ('ERROR_CALLBACK', 2300, {'request_id': -1, 'code': 2104,
                'message': 'Market data farm connection is OK:cashfarm'})])
        self.assertEqual(replay.phase, 'DISCONNECTED')
        self.assertEqual(replay.generation, 2)

    def test_order_wire_and_wrong_account_refused(self):
        with self.assertRaisesRegex(ValueError, 'WIRE_ORDER_OR_FOREIGN_OPERATION'):
            CallbackReplay(protocol()).wire(['3', '45', '0', ''])
        with self.assertRaisesRegex(ValueError, 'ACCOUNT_IDENTITY'):
            feed(CallbackReplay(protocol()), [('MANAGED_ACCOUNTS_CALLBACK', 1000,
                {'accounts': ['DU_DIFFERENT_FIXTURE'], 'exact_period_account_match': True})])

    def test_pure_math_rows_equal_original_row_function_on_synthetic_fixture(self):
        qs = quotes()
        cutoff = qs[-1]['known_at_ms']
        rows, samples, quality = research_rows(self.math, qs, 'SYNTHETIC_UNIT_FIXTURE', cutoff)
        # This in-memory fixture tests the original equations. It is not an
        # artifact claiming real data and is never emitted to a production path.
        reference, _ = self.math.dataset.rows_for_training({
            'schema': 'heptatrader.neuron-dataset.v1', 'source_kind': 'REAL_PAPER_RUNTIME',
            'scope': 'SYNTHETIC_UNIT_FIXTURE', 'instrument': 'EUR.USD', 'samples': samples},
            {'training_end_ms': cutoff, 'validation_start_ms': cutoff + 1,
             'validation_end_ms': cutoff + 2})
        reference = [row for row in reference if row['horizon_sec'] == 300]
        comparable = [{k: v for k, v in row.items() if k not in
            ('research_source_kind', 'production_admitted', 'support_interval_ms')} for row in rows]
        self.assertEqual(comparable, reference)
        self.assertGreater(len(rows), quality['maximum_disjoint_input_and_outcome_intervals'])
        self.assertFalse(quality['statistical_independence_proven'])

    def test_300s_first_endpoint_tolerance_not_relaxed(self):
        qs = quotes(removed={1350000})
        _, samples, _ = research_rows(self.math, qs, 'SYNTHETIC', qs[-1]['known_at_ms'])
        sample = next(s for s in samples if s['anchor_ms'] == 1050000)
        self.assertEqual(sample['label_reasons'][0], 'OUTCOME_MISSING')
        self.assertIsNone(sample['targets'][0])

    def test_30s_path_gap_resets_history_and_excludes_labels(self):
        qs = quotes(removed=set(range(1200000, 1250000, 10000)))
        _, samples, quality = research_rows(self.math, qs, 'SYNTHETIC', qs[-1]['known_at_ms'])
        self.assertGreater(quality['exclusions'].get('PATH_GAP', 0), 0)
        self.assertTrue(any(s['contiguous_history_reset_at_gap'] for s in samples))

    def test_future_known_quote_and_duplicate_json_refused(self):
        qs = quotes()
        with self.assertRaisesRegex(ValueError, 'QUOTE_NOT_KNOWABLE'):
            research_rows(self.math, qs, 'SYNTHETIC', qs[-1]['t'])
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_JSON_KEY'):
            strict_json('{"x":1,"x":2}')


if __name__ == '__main__':
    unittest.main(verbosity=2)
