"""Offline diagnostic-state and wire-boundary tests; no broker connection."""
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).parent
def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    out = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(out)
    return out

v2 = module('probe_v2', ROOT / 'hepta_fx_readonly_probe_v2.py')

class ProbeSemantics(unittest.TestCase):
    def test_wire_gate_is_identical_to_original(self):
        def gate(name):
            tree = ast.parse((ROOT / name).read_text())
            return ast.dump(next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == 'QuoteWireGate'))
        self.assertEqual(gate('hepta_fx_readonly_probe.py'), gate('hepta_fx_readonly_probe_v2.py'))

    def test_connecting_waits_then_requires_new_positive(self):
        f = v2.CashFarmLease()
        f.observe(2104, 'OK:hfarm')
        self.assertTrue(f.ready.is_set())
        f.observe(2119, 'Connecting:hfarm')
        self.assertFalse(f.ready.is_set())
        self.assertIsNone(f.hard_failure)
        self.assertEqual(f.phase, 'CONNECTING')
        f.observe(2104, 'OK:hfarm')
        self.assertTrue(f.ready.is_set())
        self.assertEqual(f.phase, 'READY')
        self.assertEqual([x['code'] for x in f.transitions], [2104, 2119, 2104])

    def test_real_disconnect_stays_fatal(self):
        for code, message in [(2103, 'Disconnected:cashfarm'), (1100, 'Connectivity lost'), (1101, 'Restored with data lost'), (1300, 'Port reset'), (2110, 'TWS server connection broken')]:
            with self.subTest(code=code):
                f = v2.CashFarmLease()
                f.observe(2104, 'OK:cashfarm')
                f.observe(code, message)
                self.assertIsNotNone(f.hard_failure)
                self.assertFalse(f.ready.is_set())
                f.observe(2104, 'OK:cashfarm')
                self.assertFalse(f.ready.is_set())

    def test_foreign_farm_never_grants_cash(self):
        f = v2.CashFarmLease()
        f.observe(2104, 'OK:uscrypto')
        self.assertFalse(f.ready.is_set())

    def test_old_pair_cannot_survive_farm_generation(self):
        q = v2.LiveQuoteState()
        q.market_type(1)
        q.price(1, 1.1, 1000); q.price(2, 1.2, 1000)
        self.assertIsNotNone(q.evidence(1001))
        q.invalidate_legs()
        self.assertIsNone(q.evidence(1002))
        q.price(1, 1.11, 1003)
        self.assertIsNone(q.evidence(1004))
        q.price(2, 1.21, 1005)
        self.assertIsNotNone(q.evidence(1006))
        self.assertIsNone(q.evidence(6006))
        q.market_type(3)
        self.assertIsNone(q.evidence(1006))

    def test_mutation_and_foreign_wire_frames_refused(self):
        for frame in ['3\x001\x00', '4\x001\x001116\x00', '58\x001\x00', '16\x001\x00']:
            with self.subTest(frame=repr(frame)):
                gate = v2.QuoteWireGate(26827)
                gate.check('71\x002\x0026827\x00')
                with self.assertRaises(v2.ProbeViolation): gate.check(frame)

if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ProbeSemantics)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    out = {'schema': 'heptatrader.research-quote-diagnostic-tests.v1', 'tests': result.testsRun,
        'failures': len(result.failures), 'errors': len(result.errors),
        'broker_connections': 0, 'source_sha256': hashlib.sha256((ROOT / 'hepta_fx_readonly_probe_v2.py').read_bytes()).hexdigest()}
    (ROOT / 'probe_v2_offline_tests.json').write_text(json.dumps(out, indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
