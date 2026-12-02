"""Hermetic owner-boundary tests. No systemd, market, model or feed process."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from laya_cell import feed_capacity_recovery as f


class Fixture:
    def __init__(self, home):
        self.home = home
        self.calls = []
        self.state = "activating"
        self.fail_new_start = False
        self.config_dir = home / ".config/heptatrader-laya-resident"
        self.config_dir.mkdir(parents=True, mode=0o700)
        self.unit = home / ".config/systemd/user" / f.FEED
        self.unit.parent.mkdir(parents=True, mode=0o700)
        self.root = home / ".local/state/heptatrader/synthetic"
        self.feed = self.root / "input"
        self.feed.mkdir(parents=True, mode=0o700)
        self.write(self.feed / "producer.lock", b"", 0o600)
        self.write(self.feed / "collector.log", b"retained log\n", 0o600)
        self.write(self.feed / "segment-old/quotes.jsonl", b"retained history\n", 0o600)
        inv = {"learn/laya_cell/resident_feed.py": f.sha(b"# frozen fixture\n")}
        self.runtime = home / ".local/share/heptatrader/laya-resident/releases" / f.digest(inv)
        self.write(self.runtime / "learn/laya_cell/resident_feed.py", b"# frozen fixture\n", 0o400)
        self.c = {"schema": "heptatrader.laya-resident-config.v1", "automatic_trading": False,
                  "require_worker_sandbox": True, "runtime_directory": str(self.runtime),
                  "runtime_sha256": inv, "state_root": str(self.root),
                  "feed_directory": str(self.feed), "feed_max_bytes": f.GIB,
                  "period_sha256": "1" * 64}
        self.path = self.config_dir / (f.digest({"release_id": self.runtime.name,
                                               "configuration": self.c}) + ".json")
        self.write(self.path, f.canonical(self.c) + b"\n", 0o400)
        self.capacity = {**self.c, "state_max_bytes": 12 * f.GIB,
                         "state_admission_reserve_bytes": f.GIB // 2,
                         "filesystem_reserve_bytes": 10 * f.GIB}
        cap_path = self.config_dir / ("a" * 64 + ".json")
        cap_raw = f.canonical(self.capacity) + b"\n"
        self.write(cap_path, cap_raw, 0o400)
        guard = {"schema": "heptatrader.resident-admission-wrapper-config.v1",
                 "trade_authority": False, "original_config": str(cap_path),
                 "original_config_sha256": f.sha(cap_raw)}
        self.guard_path = self.config_dir / ("b" * 64 + ".json")
        self.write(self.guard_path, f.canonical(guard) + b"\n", 0o400)
        unit = ("[Unit]\nDescription=HeptaTrader Read-only quote source for Laya candidates\n"
                "[Service]\nExecStart=/usr/bin/python3 -B -m laya_cell.resident_feed --config "
                + str(self.path) + "\nWorkingDirectory=" + str(self.runtime)
                + "\nCPUQuota=20%\nMemoryMax=256M\nRestrictAddressFamilies=AF_UNIX\n")
        self.write(self.unit, unit.encode(), 0o600)
        self.before_unit = self.unit.read_bytes()
        self.before_config = self.path.read_bytes()
        self.peer = self.unit.parent / f.TRAINER
        self.write(self.peer, b"protected training unit\n", 0o600)
        self.observed = {"feed": {"bytes": f.GIB + 100, "files": 4},
                         "state": {"admission_ready": True}, "projected_additional_bytes": f.GIB}
        self.evidence = home / "evidence"
        self.evidence.mkdir(mode=0o700)

    def write(self, path, data, mode):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_bytes(data)
        path.chmod(mode)

    def target_config(self):
        return next(line.split("--config ", 1)[1] for line in self.unit.read_text().splitlines()
                    if line.startswith("ExecStart="))

    def show(self, name):
        common = {"ActiveState": "active", "SubState": "running", "MainPID": "444",
                  "ExecMainStatus": "0", "FragmentPath": str(self.unit.parent / name),
                  "DropInPaths": "", "UnitFileState": "enabled", "NRestarts": "5",
                  "ExecMainStartTimestampMonotonic": "100"}
        if name == f.FEED:
            active = self.state == "active"
            common.update(ActiveState=self.state,
                          SubState="running" if active else "auto-restart" if self.state == "activating" else "dead",
                          MainPID="888" if active else "0",
                          ExecMainStatus="0" if active else "1",
                          ExecStart="{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -B -m "
                                    "laya_cell.resident_feed --config " + self.target_config() + " ; }")
        elif name == f.TRAINER:
            common["ExecStart"] = ("{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -B -m "
                                  "historical_training.resident_resource_guard --config "
                                  + str(self.guard_path) + " --role trainer ; }")
        else:
            common["ExecStart"] = "{ path=/bin/protected ; argv[]=/bin/protected ; }"
        return common

    def systemctl(self, *args, **kwargs):
        self.calls.append(args)
        if args == ("stop", f.FEED):
            self.state = "inactive"
        elif args == ("start", f.FEED):
            if self.target_config() == str(self.path):
                self.state = "activating"
            else:
                if self.fail_new_start:
                    raise f.ContractError("SYNTHETIC_NEW_START_FAILURE")
                self.state = "active"
                progress = {"schema": "heptatrader.laya-feed-status.v1",
                            "at_ms": f.time.time_ns() // 1000000,
                            "period_sha256": self.c["period_sha256"],
                            "broker_orders_sent": 0, "process_state": "RUNNING"}
                self.write(self.feed / "status.json", f.canonical(progress) + b"\n", 0o600)
                with (self.feed / "collector.log").open("ab") as out:
                    out.write(b"new legitimate log\n")
                self.write(self.feed / "segment-new/quotes.jsonl", b"new separate history\n", 0o600)
        elif args != ("daemon-reload",):
            raise AssertionError("Unexpected service action: " + repr(args))
        return None

    def prepare(self):
        return f.prepare(self.path, f.sha(self.before_config), f.sha(self.before_unit))


class OwnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="hepta-feed-owner-")
        self.fixture = Fixture(Path(self.temp.name))
        self.patches = [
            patch.object(Path, "home", return_value=self.fixture.home),
            patch.object(f, "show", side_effect=self.fixture.show),
            patch.object(f, "systemctl", side_effect=self.fixture.systemctl),
            patch.object(f, "capacity_check", return_value=self.fixture.observed),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def test_preflight_is_read_only_and_changes_only_capacity_and_config_path(self):
        q = self.fixture
        plan, ctx = q.prepare()
        self.assertEqual(q.calls, [])
        self.assertEqual(q.unit.read_bytes(), q.before_unit)
        self.assertFalse(Path(plan["new_configuration"]).exists())
        after = f.parse(ctx["next_raw"])
        self.assertEqual({k for k in q.c if q.c[k] != after[k]}, {"feed_max_bytes"})
        self.assertEqual(after["feed_max_bytes"], 2 * f.GIB)
        self.assertEqual(ctx["next_unit"].replace(plan["new_configuration"].encode(),
                                                str(q.path).encode()), q.before_unit)

    def test_success_preserves_real_history_runtime_and_other_services(self):
        q = self.fixture
        plan, ctx = q.prepare()
        result = f.transaction(plan, ctx, q.evidence, observe_seconds=0)
        self.assertEqual(result["status"], "CAPACITY_UNBLOCKED_SOURCE_HEALTH_SEPARATE")
        self.assertEqual((q.feed / "segment-old/quotes.jsonl").read_bytes(), b"retained history\n")
        self.assertTrue((q.feed / "collector.log").read_bytes().startswith(b"retained log\n"))
        self.assertEqual(q.peer.read_bytes(), b"protected training unit\n")
        self.assertEqual(q.path.read_bytes(), q.before_config)
        self.assertEqual(q.unit.read_bytes(), ctx["next_unit"])
        self.assertEqual(q.calls, [("stop", f.FEED), ("daemon-reload",), ("start", f.FEED)])
        self.assertTrue((q.evidence / "RESULT.json").is_file())

    def test_failed_start_restores_exact_old_unit_and_retains_failed_evidence(self):
        q = self.fixture
        q.fail_new_start = True
        plan, ctx = q.prepare()
        with self.assertRaisesRegex(f.ContractError, "SYNTHETIC_NEW_START_FAILURE"):
            f.transaction(plan, ctx, q.evidence, observe_seconds=0)
        self.assertEqual(q.unit.read_bytes(), q.before_unit)
        self.assertEqual(q.path.read_bytes(), q.before_config)
        failure = f.parse((q.evidence / "FAILED_PREFIX.json").read_bytes())
        self.assertTrue(failure["original_unit_restored"])
        self.assertIsNone(failure["rollback_error"])
        self.assertTrue(Path(plan["new_configuration"]).is_file())
        self.assertEqual(q.calls[-3:], [("stop", f.FEED), ("daemon-reload",), ("start", f.FEED)])

    def test_error_after_rename_still_restores_published_bytes(self):
        q = self.fixture
        plan, ctx = q.prepare()
        real_replace = f.replace_snapshot
        count = 0
        def fail_after_first(*args, **kwargs):
            nonlocal count
            count += 1
            real_replace(*args, **kwargs)
            if count == 1:
                raise OSError("SYNTHETIC_POST_RENAME_FSYNC_FAILURE")
        with patch.object(f, "replace_snapshot", side_effect=fail_after_first):
            with self.assertRaisesRegex(OSError, "POST_RENAME"):
                f.transaction(plan, ctx, q.evidence, observe_seconds=0)
        self.assertEqual(count, 2)
        self.assertEqual(q.unit.read_bytes(), q.before_unit)
        self.assertTrue(f.parse((q.evidence / "FAILED_PREFIX.json").read_bytes())["original_unit_restored"])

    def test_foreign_replacement_is_preserved_during_compensation(self):
        q = self.fixture
        plan, ctx = q.prepare()
        real_replace = f.replace_snapshot
        def replace_then_foreign(*args, **kwargs):
            real_replace(*args, **kwargs)
            q.write(q.unit, b"foreign owner changed unit\n", 0o600)
            raise OSError("SYNTHETIC_CONCURRENT_OWNER")
        with patch.object(f, "replace_snapshot", side_effect=replace_then_foreign):
            with self.assertRaisesRegex(OSError, "CONCURRENT_OWNER"):
                f.transaction(plan, ctx, q.evidence, observe_seconds=0)
        self.assertEqual(q.unit.read_bytes(), b"foreign owner changed unit\n")
        failure = f.parse((q.evidence / "FAILED_PREFIX.json").read_bytes())
        self.assertFalse(failure["original_unit_restored"])
        self.assertEqual(failure["rollback_error"]["error"], "ROLLBACK_REFUSES_FOREIGN_UNIT")

    def test_history_change_is_detected_without_overwriting_it(self):
        q = self.fixture
        records = f.history_snapshot(q.feed)
        history = q.feed / "segment-old/quotes.jsonl"
        history.write_bytes(b"external changed bytes\n")
        with self.assertRaisesRegex(f.ContractError, "OLD_HISTORY_CHANGED"):
            f.verify_history(q.feed, records)
        self.assertEqual(history.read_bytes(), b"external changed bytes\n")

    def test_config_and_runtime_tamper_reject_before_service_action(self):
        q = self.fixture
        q.path.chmod(0o600)
        q.path.write_bytes(q.before_config.replace(b'"automatic_trading":false', b'"automatic_trading":true'))
        q.path.chmod(0o400)
        with self.assertRaisesRegex(f.ContractError, "CONFIGURATION_HASH_CHANGED"):
            q.prepare()
        self.assertEqual(q.calls, [])

    def test_symlink_history_refuses_before_read(self):
        q = self.fixture
        target = q.feed / "segment-old/quotes.jsonl"
        (q.feed / "alias").symlink_to(target)
        with self.assertRaisesRegex(f.ContractError, "HISTORY_SYMLINK"):
            f.history_snapshot(q.feed)

    def test_forbidden_transition_does_not_become_general_quota_override(self):
        q = self.fixture
        for bad in ({**q.c, "feed_max_bytes": 4 * f.GIB},
                    {**q.c, "feed_max_bytes": 2 * f.GIB, "automatic_trading": True},
                    {**q.c, "feed_max_bytes": 2 * f.GIB, "state_max_bytes": 16 * f.GIB}):
            with self.assertRaises(f.ContractError):
                f.validate_transition(q.c, bad)


class CapacityTests(unittest.TestCase):
    def test_existing_state_and_filesystem_reserves_include_segment_overshoot(self):
        usage = {"bytes": f.GIB + 100, "files": 4}
        state = {"admission_ready": True, "state_used_bytes": 2 * f.GIB,
                 "state_max_bytes": 12 * f.GIB, "admission_reserve_bytes": f.GIB // 2,
                 "filesystem_available_bytes": 100 * f.GIB, "filesystem_reserve_bytes": 10 * f.GIB}
        with patch.object(f, "tree_usage", return_value=usage), patch.object(f, "inspect_storage", return_value=state):
            result = f.capacity_check({}, Path("/synthetic"))
            self.assertEqual(result["projected_additional_bytes"], f.GIB - 100 + 65 * 1024**2)
            for change in ({"admission_ready": False}, {"state_max_bytes": 3 * f.GIB},
                           {"filesystem_available_bytes": 10 * f.GIB}):
                with patch.object(f, "inspect_storage", return_value={**state, **change}):
                    with self.assertRaises(f.ContractError):
                        f.capacity_check({}, Path("/synthetic"))


class ProtectedObservationTests(unittest.TestCase):
    def sample(self, pid="0", stamp="100", display="old", command="/bin/protected"):
        return {"peer": {"MainPID": pid, "ExecMainStartTimestampMonotonic": stamp,
                         "ExecStart": "{ path=" + command + " ; argv[]=" + command +
                                      " ; start_time=[" + display + "] ; }",
                         "NRestarts": "5", "ActiveState": "activating", "SubState": "auto-restart"}}

    def test_exited_process_display_changes_are_not_live_identity_changes(self):
        before, after = self.sample(), self.sample(stamp="200", display="new")
        after["peer"]["NRestarts"] = "6"
        self.assertTrue(f.protected_processes_equal(before, after))
        self.assertNotEqual(before, after)

    def test_at_style_different_executable_with_same_argv_rejects(self):
        before, after = self.sample(), self.sample()
        after["peer"]["ExecStart"] = after["peer"]["ExecStart"].replace(
            "path=/bin/protected", "path=/bin/foreign", 1)
        self.assertEqual(f.argv_of(before["peer"]["ExecStart"]), f.argv_of(after["peer"]["ExecStart"]))
        self.assertFalse(f.protected_processes_equal(before, after))

    def test_live_pid_incarnation_or_command_changes_still_reject(self):
        for before, after in (
            (self.sample("7"), self.sample("8")),
            (self.sample("7"), self.sample("7", stamp="200")),
            (self.sample(), self.sample(command="/bin/foreign")),
            (self.sample(), self.sample("9")),
        ):
            self.assertFalse(f.protected_processes_equal(before, after))


if __name__ == "__main__":
    unittest.main(verbosity=2)
