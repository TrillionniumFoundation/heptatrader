"""Explicit, bounded 1-to-2 GiB recovery for an already owned read-only feed.

This config-only owner operation does not stage a runtime, prune evidence,
change resource guards, select a model, or grant trading authority. The existing
trainer/evaluator recovery allowlist is unchanged. Default operation is read-only.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import time
from pathlib import Path

from .immutable_files import replace_snapshot, text_snapshot, write_immutable
from .integrity import ContractError, canonical, digest
from .resident_budget import GIB, inspect as inspect_storage

FEED = "heptatrader-laya-feed.service"
TRAINER = "heptatrader-laya-trainer.service"
OLD_LIMIT = GIB
NEW_LIMIT = 2 * GIB
MAX_SOURCE_BYTES = 16 * 1024**2
MAX_EVIDENCE_BYTES = 16 * 1024**2
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
PROTECTED = (
    TRAINER, "heptatrader-laya-evaluator.service",
    "heptatrader-paper-driver.service", "heptatrader-crypto-driver.service",
    "heptatrader-execution.service", "heptatrader-gateway.service",
    "heptatrader-paired-price-predictor.service",
    "heptatrader-paired-price-evaluator.service",
    "heptatrader-temporal-fusion-predictor.service",
    "heptatrader-temporal-fusion-evaluator.service",
)


def require(condition, reason):
    if not condition:
        raise ContractError(reason)


def parse(raw):
    def unique(items):
        value = {}
        for key, item in items:
            require(key not in value, "DUPLICATE_JSON_KEY")
            value[key] = item
        return value
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: require(False, "NONFINITE_JSON"))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def regular(path, maximum=MAX_SOURCE_BYTES, mode=None):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path, "CANONICAL_PATH_REQUIRED")
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid()
            and st.st_nlink == 1 and st.st_size <= maximum, "OWNED_REGULAR_FILE_REQUIRED")
    require(mode is None or stat.S_IMODE(st.st_mode) == mode, "FILE_MODE_CHANGED")
    return st


def snapshot(path, maximum=MAX_SOURCE_BYTES, mode=None):
    regular(path, maximum, mode)
    result = text_snapshot(Path(path), "SNAPSHOT_CHANGED")
    regular(path, maximum, mode)
    return result


def checked_json(path, expected):
    snap = snapshot(path, 1024**2, 0o400)
    require(sha(snap[1]) == expected, "CONFIGURATION_HASH_CHANGED")
    value = parse(snap[1])
    require(type(value) is dict, "CONFIGURATION_OBJECT_REQUIRED")
    return value, snap


def systemctl(*args, check=True):
    p = subprocess.run(["systemctl", "--user", *args], capture_output=True,
                       text=True, timeout=30)
    if check and p.returncode:
        raise ContractError("SYSTEMCTL_" + args[0].upper() + "_FAILED")
    return p


def show(name):
    properties = ("ActiveState", "SubState", "MainPID", "ExecMainStatus",
                  "FragmentPath", "DropInPaths", "ExecStart", "UnitFileState",
                  "NRestarts", "ExecMainStartTimestampMonotonic")
    p = systemctl("show", name, *[item for k in properties for item in ("-p", k)])
    return dict(line.split("=", 1) for line in p.stdout.splitlines() if "=" in line)


def argv_of(value):
    require(value.count("argv[]=") == 1, "ONE_EFFECTIVE_COMMAND_REQUIRED")
    body = value.split("argv[]=", 1)[1].split(" ;", 1)[0]
    return shlex.split(body)


def executable_of(value):
    require(value.count("argv[]=") == 1, "ONE_EFFECTIVE_COMMAND_REQUIRED")
    match = re.match(r"^\{\s*path=(.*?)\s*;\s*argv\[\]=", value)
    require(match is not None and bool(match.group(1).strip()), "EFFECTIVE_EXECUTABLE_REQUIRED")
    return match.group(1).strip()


def leaf_inventory(home):
    """Preserve unit/drop-in bytes and symlink leaves without following them."""
    answer = {}
    for root in (home / ".config/systemd/user", home / ".config/systemd/user.control"):
        if not root.exists():
            continue
        for p in sorted(root.rglob("*")):
            relative = str(p.relative_to(home))
            if "heptatrader" not in relative or p == home / ".config/systemd/user" / FEED:
                continue
            st = p.lstat()
            if stat.S_ISREG(st.st_mode):
                answer[relative] = {"sha256": sha(p.read_bytes()), "mode": stat.S_IMODE(st.st_mode)}
            elif stat.S_ISLNK(st.st_mode):
                answer[relative] = {"link": os.readlink(p)}
    return answer


def protect_states():
    return {n: {k: v for k, v in show(n).items()
                if k in ("MainPID", "ExecStart", "ExecMainStartTimestampMonotonic",
                         "ActiveState", "SubState", "NRestarts")}
            for n in PROTECTED}


def protected_processes_equal(before, after):
    """Compare live identities and effective commands, not exited-run display data.

    A service with MainPID=0 at both observations has no retained live process.
    Its existing on-failure timer can update the last exited command's display
    timestamps. Preserve those observations, while still rejecting changed
    configured commands, any endpoint PID change, or a live PID incarnation.
    """
    if set(before) != set(after):
        return False
    for name, old in before.items():
        new = after[name]
        if old["MainPID"] != new["MainPID"]:
            return False
        old_exec, new_exec = old["ExecStart"], new["ExecStart"]
        old_argv = argv_of(old_exec) if old_exec else []
        new_argv = argv_of(new_exec) if new_exec else []
        if old_argv != new_argv:
            return False
        if old_exec and executable_of(old_exec) != executable_of(new_exec):
            return False
        if old["MainPID"] != "0" and old["ExecMainStartTimestampMonotonic"] != new["ExecMainStartTimestampMonotonic"]:
            return False
    return True


def reconcile_previous(home, previous):
    if previous is None:
        return None
    require(HEX64.fullmatch(previous), "PREVIOUS_PLAN_ID")
    root = home / ".local/state/heptatrader/feed-capacity-repairs" / previous
    failure_snap = snapshot(root / "FAILED_PREFIX.json", 65536, 0o400)
    failure = parse(failure_snap[1])
    previous_plan = parse(snapshot(root / "PLAN.json", 1024**2, 0o400)[1])
    require(digest(previous_plan) == previous and not (root / "RESULT.json").exists(),
            "PREVIOUS_FAILED_PLAN_IDENTITY")
    require(failure.get("original_unit_restored") is True and failure.get("rollback_error") is None,
            "PREVIOUS_COMPENSATION_NOT_CONFIRMED")
    unit = home / ".config/systemd/user" / FEED
    require(sha(snapshot(unit, 16384, 0o600)[1]) == previous_plan["old_unit_sha256"]
            and sha(snapshot(Path(previous_plan["old_configuration"]), 1024**2, 0o400)[1])
            == previous_plan["old_configuration_sha256"], "PREVIOUS_RESTORATION_DRIFT")
    return {"plan_sha256": previous, "failed_prefix_sha256": sha(failure_snap[1]),
            "old_unit_and_configuration_restoration_reverified": True}


def validate_transition(before, after):
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    require(changed == {"feed_max_bytes"}, "ONLY_FEED_CAPACITY_MAY_CHANGE")
    require(type(before.get("feed_max_bytes")) is int and before["feed_max_bytes"] == OLD_LIMIT
            and type(after.get("feed_max_bytes")) is int and after["feed_max_bytes"] == NEW_LIMIT,
            "ONLY_EXPLICIT_1_TO_2_GIB_FEED_RECOVERY")
    require(after.get("automatic_trading") is False
            and after.get("require_worker_sandbox") is True, "NO_NEW_AUTHORITY")
    return changed


def runtime_inventory(config, home):
    root = Path(config["runtime_directory"])
    parent = home / ".local/share/heptatrader/laya-resident/releases"
    require(root.parent == parent and root.resolve() == root and HEX64.fullmatch(root.name),
            "PINNED_RUNTIME_DIRECTORY_REQUIRED")
    inv = config["runtime_sha256"]
    require(type(inv) is dict and 1 <= len(inv) <= 256 and digest(inv) == root.name,
            "RUNTIME_MANIFEST_IDENTITY")
    total = 0
    for name, expected in sorted(inv.items()):
        require(type(name) is str and type(expected) is str and HEX64.fullmatch(expected),
                "RUNTIME_MEMBER_IDENTITY")
        p = root / name
        require(not Path(name).is_absolute() and ".." not in Path(name).parts
                and p.is_relative_to(root), "RUNTIME_MEMBER_SCOPE")
        st = regular(p, MAX_SOURCE_BYTES, 0o500 if name.startswith("bin/") else 0o400)
        total += st.st_size
        require(total <= MAX_SOURCE_BYTES, "RUNTIME_SOURCE_TOTAL_BOUND")
        require(sha(p.read_bytes()) == expected, "IMMUTABLE_RUNTIME_CHANGED")
    return root, inv


def live_capacity_config(home, state_root, feed_root):
    effective = show(TRAINER)
    argv = argv_of(effective["ExecStart"])
    require(len(argv) == 8 and argv[1:4] == ["-B", "-m", "historical_training.resident_resource_guard"]
            and argv[4] == "--config" and argv[6:] == ["--role", "trainer"],
            "RECOGNIZED_LIVE_TRAINER_GUARD_REQUIRED")
    require(executable_of(effective["ExecStart"]) == argv[0], "LIVE_GUARD_EXECUTABLE_CHANGED")
    guard_path = Path(argv[5])
    require(guard_path.parent == home / ".config/heptatrader-laya-resident",
            "GUARD_CONFIG_SCOPE")
    guard_snap = snapshot(guard_path, 1024**2, 0o400)
    guard = parse(guard_snap[1])
    require(guard.get("schema") == "heptatrader.resident-admission-wrapper-config.v1"
            and guard.get("trade_authority") is False, "UNCHANGED_READ_ONLY_TRAINER_GUARD")
    original_path = Path(guard["original_config"])
    require(original_path.parent == home / ".config/heptatrader-laya-resident",
            "CAPACITY_CONFIG_SCOPE")
    capacity, capacity_snap = checked_json(original_path, guard["original_config_sha256"])
    require(capacity.get("schema") == "heptatrader.laya-resident-config.v1"
            and capacity.get("automatic_trading") is False
            and capacity.get("state_root") == str(state_root)
            and capacity.get("feed_directory") == str(feed_root), "SHARED_STATE_CAPACITY_REQUIRED")
    require(capacity.get("state_admission_reserve_bytes", -1) >= GIB // 2
            and capacity.get("filesystem_reserve_bytes", -1) >= 10 * GIB,
            "EXISTING_RESERVES_REQUIRED")
    return capacity, {
        "guard_path": str(guard_path), "guard_sha256": sha(guard_snap[1]),
        "capacity_path": str(original_path), "capacity_sha256": sha(capacity_snap[1]),
        "effective_trainer_argv": argv,
    }


def tree_usage(root):
    total = count = 0
    for p in root.rglob("*"):
        try:
            st = p.lstat()
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(st.st_mode), "FEED_TREE_SYMLINK")
        require(stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode), "FEED_TREE_SPECIAL_FILE")
        if stat.S_ISREG(st.st_mode):
            total += st.st_size
            count += 1
    return {"bytes": total, "files": count}


def capacity_check(config, feed_root):
    used = tree_usage(feed_root)
    state = inspect_storage(config)
    require(state["admission_ready"], "EXISTING_STATE_ADMISSION_BLOCKED")
    # The legacy feed checks at segment boundaries. Retain one maximum segment
    # plus bounded metadata overshoot, rather than calling its threshold a hard quota.
    added = max(0, NEW_LIMIT - used["bytes"]) + 65 * 1024**2
    require(state["state_used_bytes"] + added + state["admission_reserve_bytes"]
            <= state["state_max_bytes"], "PROJECTED_FEED_STATE_HEADROOM")
    require(state["filesystem_available_bytes"] >= added
            + state["filesystem_reserve_bytes"] + state["admission_reserve_bytes"],
            "PROJECTED_FEED_FILESYSTEM_HEADROOM")
    require(OLD_LIMIT < used["bytes"] < NEW_LIMIT, "CURRENT_FEED_CAPACITY_FAILURE_REQUIRED")
    return {"feed": used, "state": state, "projected_additional_bytes": added}


def prepare(config_path, expected_config, expected_unit, previous=None):
    home = Path.home()
    require(os.geteuid() != 0, "USER_SERVICE_ONLY")
    path = Path(config_path)
    require(path.parent == home / ".config/heptatrader-laya-resident"
            and path.suffix == ".json" and HEX64.fullmatch(path.stem), "OWNED_CONFIG_SCOPE")
    c, config_snap = checked_json(path, expected_config)
    require(c.get("schema") == "heptatrader.laya-resident-config.v1", "CONFIG_SCHEMA")
    after = {**c, "feed_max_bytes": NEW_LIMIT}
    validate_transition(c, after)
    runtime, inv = runtime_inventory(c, home)
    require(digest({"release_id": runtime.name, "configuration": c}) == path.stem,
            "CONFIGURATION_CONTENT_ADDRESS")
    root, feed_root = Path(c["state_root"]), Path(c["feed_directory"])
    require(root.is_absolute() and root.resolve() == root and root.is_dir()
            and feed_root == root / "input" and feed_root.resolve() == feed_root,
            "OWNED_FEED_DIRECTORY_SCOPE")
    unit = home / ".config/systemd/user" / FEED
    unit_snap = snapshot(unit, 16384, 0o600)
    require(sha(unit_snap[1]) == expected_unit, "FEED_UNIT_HASH_CHANGED")
    old_line = "ExecStart=/usr/bin/python3 -B -m laya_cell.resident_feed --config " + str(path)
    lines = unit_snap[0].splitlines()
    require(lines.count(old_line) == 1 and sum(x.startswith("ExecStart=") for x in lines) == 1
            and "Description=HeptaTrader Read-only quote source for Laya candidates" in lines
            and "WorkingDirectory=" + str(runtime) in lines, "OWNED_FEED_UNIT_REQUIRED")
    effective = show(FEED)
    require(effective["FragmentPath"] == str(unit)
            and executable_of(effective["ExecStart"]) == "/usr/bin/python3"
            and argv_of(effective["ExecStart"]) == ["/usr/bin/python3", "-B", "-m",
                "laya_cell.resident_feed", "--config", str(path)], "EFFECTIVE_FEED_COMMAND_CHANGED")
    require(effective["ActiveState"] == "activating" and effective["SubState"] == "auto-restart"
            and effective["MainPID"] == "0" and effective["ExecMainStatus"] == "1",
            "ONLY_EXISTING_FAILED_FEED_MAY_RECOVER")
    capacity, capacity_binding = live_capacity_config(home, root, feed_root)
    observed = capacity_check(capacity, feed_root)
    next_id = digest({"release_id": runtime.name, "configuration": after})
    next_path = path.parent / (next_id + ".json")
    next_raw = canonical(after) + b"\n"
    next_unit = unit_snap[1].replace(old_line.encode(), old_line.replace(str(path), str(next_path)).encode(), 1)
    require(next_unit != unit_snap[1], "NONEMPTY_CONFIGURATION_SWITCH")
    plan = {
        "schema": "heptatrader.feed-capacity-recovery-plan.v2",
        "operation_source_sha256": sha(Path(__file__).read_bytes()),
        "previous_compensated_attempt": reconcile_previous(home, previous),
        "old_configuration": str(path), "old_configuration_sha256": sha(config_snap[1]),
        "new_configuration": str(next_path), "new_configuration_sha256": sha(next_raw),
        "old_unit_sha256": sha(unit_snap[1]), "new_unit_sha256": sha(next_unit),
        "runtime_directory": str(runtime), "runtime_manifest_digest": digest(inv),
        "old_limit_bytes": OLD_LIMIT, "new_limit_bytes": NEW_LIMIT,
        "only_config_key_changed": "feed_max_bytes",
        "capacity_binding": capacity_binding,
        "protected_unit_files": leaf_inventory(home),
        "effective_feed_dropins": effective["DropInPaths"],
        "enabled_state": effective["UnitFileState"],
        "automatic_trading": False, "runtime_replaced": False, "history_pruning": False,
        "guard_limits_changed": False,
    }
    return plan, {"home": home, "config": c, "config_snap": config_snap, "unit": unit,
                  "unit_snap": unit_snap, "next_raw": next_raw, "next_unit": next_unit,
                  "feed_root": feed_root, "capacity": capacity, "observed": observed}


def save(evidence, name, value):
    raw = value if isinstance(value, bytes) else canonical(value) + b"\n"
    require(sum(p.stat().st_size for p in evidence.iterdir() if p.is_file())
            + len(raw) <= MAX_EVIDENCE_BYTES, "RECOVERY_EVIDENCE_BOUND")
    write_immutable(evidence / name, raw, 0o400, "RECOVERY_EVIDENCE_CONFLICT")


def file_digest(path, length=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                and before.st_uid == os.geteuid(), "HISTORY_REGULAR_OWNED_REQUIRED")
        remaining = before.st_size if length is None else length
        require(remaining <= before.st_size, "HISTORY_TRUNCATED")
        result = hashlib.sha256()
        while remaining:
            chunk = os.read(fd, min(1024**2, remaining))
            require(bool(chunk), "HISTORY_SHORT_READ")
            result.update(chunk)
            remaining -= len(chunk)
        after = os.fstat(fd)
        path_after = Path(path).lstat()
        require((before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)
                == (path_after.st_dev, path_after.st_ino), "HISTORY_REPLACED")
        if length is None:
            version = lambda v: (v.st_dev, v.st_ino, v.st_size, v.st_mtime_ns,
                                  v.st_ctime_ns, v.st_mode, v.st_uid, v.st_nlink)
            require(version(before) == version(after) == version(path_after), "HISTORY_CHANGED_DURING_READ")
        return result.hexdigest(), before.st_size
    finally:
        os.close(fd)


def history_snapshot(root):
    """Every old quote and immutable archive file; mutable status is separate."""
    records = {}
    for p in sorted(root.rglob("*")):
        st = p.lstat()
        require(not stat.S_ISLNK(st.st_mode), "HISTORY_SYMLINK")
        if not stat.S_ISREG(st.st_mode):
            continue
        name = str(p.relative_to(root))
        # Feed progress and current producer lock are mutable control state.
        # Segment files are from the stopped producer; completed old segments
        # and every other retained file are verified byte-for-byte below.
        if name in ("status.json", "producer.lock"):
            continue
        value, length = file_digest(p)
        records[name] = {"sha256": value, "bytes": length,
                         "append_only": name == "collector.log"}
    return records


def verify_history(root, records):
    for name, expected in records.items():
        p = root / name
        value, length = file_digest(p, expected["bytes"] if expected["append_only"] else None)
        require(value == expected["sha256"] and
                (length >= expected["bytes"] if expected["append_only"] else length == expected["bytes"]),
                "OLD_HISTORY_CHANGED")
    return len(records)


def transaction(plan, ctx, evidence, observe_seconds=10):
    """Owner-compensated ordinary failures; no process-crash recovery claim."""
    home, unit = ctx["home"], ctx["unit"]
    save(evidence, "PLAN.json", plan)
    save(evidence, "PREFLIGHT.json", ctx["observed"])
    save(evidence, "UNIT.before", ctx["unit_snap"][1])
    save(evidence, "CONFIG.before.json", ctx["config_snap"][1])
    write_immutable(Path(plan["new_configuration"]), ctx["next_raw"], 0o400,
                    "IMMUTABLE_FEED_CONFIGURATION_CONFLICT")
    peers = protect_states()
    save(evidence, "PROTECTED.before.json", peers)
    save(evidence, "STOP_INTENT.json", {"unit": FEED, "at_ns": time.time_ns()})
    stopped = switched = stop_attempted = False
    producer_fd = None
    try:
        stop_attempted = True
        systemctl("stop", FEED)
        stopped = True
        inactive = show(FEED)
        require(inactive["MainPID"] == "0" and inactive["ActiveState"] == "inactive",
                "FEED_DID_NOT_STOP")
        lock = ctx["feed_root"] / "producer.lock"
        regular(lock, 1024, 0o600)
        producer_fd = os.open(lock, os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        fcntl.flock(producer_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        capacity_check(ctx["capacity"], ctx["feed_root"])
        history = history_snapshot(ctx["feed_root"])
        save(evidence, "HISTORY.before.json", history)
        require(leaf_inventory(home) == plan["protected_unit_files"], "PROTECTED_UNIT_FILE_CHANGED")
        require(live_capacity_config(home, Path(ctx["config"]["state_root"]),
                    ctx["feed_root"])[1] == plan["capacity_binding"], "LIVE_CAPACITY_BINDING_CHANGED")
        runtime_inventory(ctx["config"], home)
        require(snapshot(Path(plan["old_configuration"]), 1024**2, 0o400) == ctx["config_snap"],
                "OLD_CONFIGURATION_CHANGED")
        save(evidence, "SWITCH_INTENT.json", {"new_unit_sha256": plan["new_unit_sha256"]})
        replace_snapshot(unit, ctx["next_unit"], 0o600, "FEED_UNIT_CONCURRENT_CHANGE", ctx["unit_snap"])
        switched = True
        systemctl("daemon-reload")
        os.close(producer_fd)
        producer_fd = None
        start_ms = time.time_ns() // 1000000
        systemctl("start", FEED)
        deadline = time.monotonic() + observe_seconds
        statuses = []
        while True:
            current = show(FEED)
            statuses.append(current)
            require(current["ActiveState"] == "active" and int(current["MainPID"]) > 0,
                    "RECOVERED_FEED_NOT_ACTIVE")
            require(current["FragmentPath"] == str(unit)
                    and executable_of(current["ExecStart"]) == "/usr/bin/python3"
                    and argv_of(current["ExecStart"]) == ["/usr/bin/python3", "-B", "-m",
                        "laya_cell.resident_feed", "--config", plan["new_configuration"]]
                    and current["DropInPaths"] == plan["effective_feed_dropins"]
                    and current["UnitFileState"] == plan["enabled_state"], "FEED_EXECUTION_BINDING_CHANGED")
            if time.monotonic() >= deadline:
                break
            time.sleep(min(1.0, deadline - time.monotonic()))
        count = verify_history(ctx["feed_root"], history)
        require(leaf_inventory(home) == plan["protected_unit_files"], "PROTECTED_UNIT_FILE_CHANGED")
        peers_after = protect_states()
        save(evidence, "PROTECTED.after.json", peers_after)
        require(protected_processes_equal(peers, peers_after), "PROTECTED_SERVICE_CHANGED")
        require(snapshot(unit, 16384, 0o600)[1] == ctx["next_unit"], "NEW_UNIT_CHANGED")
        require(snapshot(Path(plan["old_configuration"]), 1024**2, 0o400) == ctx["config_snap"],
                "OLD_CONFIGURATION_CHANGED")
        runtime_inventory(ctx["config"], home)
        progress = parse(snapshot(ctx["feed_root"] / "status.json", 65536)[1])
        require(progress.get("schema") == "heptatrader.laya-feed-status.v1"
                and progress.get("period_sha256") == ctx["config"]["period_sha256"]
                and progress.get("broker_orders_sent") == 0
                and type(progress.get("at_ms")) is int and progress["at_ms"] >= start_ms
                and progress.get("process_state") == "RUNNING",
                "FEED_PROGRESS_BINDING")
        result = {"schema": "heptatrader.feed-capacity-recovery.v1",
                  "status": "CAPACITY_UNBLOCKED_SOURCE_HEALTH_SEPARATE",
                  "plan_digest": digest(plan), "at_ns": time.time_ns(),
                  "old_history_files_verified": count, "history_bytes_deleted": 0,
                  "runtime_replaced": False, "trading_authority": False,
                  "model_selected": False, "resource_guards_changed": False,
                  "service_observations": statuses, "feed_progress": progress,
                  "protected_live_endpoint_identities_and_effective_commands_preserved": True,
                  "protected_lifecycle_metadata_changed": [n for n in peers if peers[n] != peers_after[n]],
                  "uninterrupted_protected_service_uptime_claimed": False,
                  "compensation_scope": "OWNER_ORDINARY_FAILURE_PATH",
                  "process_crash_recovery_claimed": False}
        save(evidence, "RESULT.json", result)
        return result
    except BaseException as exc:
        if producer_fd is not None:
            os.close(producer_fd)
            producer_fd = None
        failure = {"error_type": type(exc).__name__, "error": str(exc)[:300],
                   "stop_attempted": stop_attempted, "stopped": stopped, "switched": switched, "at_ns": time.time_ns()}
        rollback_error = None
        try:
            if stop_attempted:
                now = snapshot(unit, 16384, 0o600)
                require(now[1] in (ctx["unit_snap"][1], ctx["next_unit"]),
                        "ROLLBACK_REFUSES_FOREIGN_UNIT")
                # replace_snapshot can publish the rename and then raise on
                # a later fsync. Inspect actual bytes, not only a success flag.
                actual_new = now[1] == ctx["next_unit"]
                if actual_new:
                    systemctl("stop", FEED)
                    replace_snapshot(unit, ctx["unit_snap"][1], 0o600, "ROLLBACK_UNIT_CHANGED", now)
                    systemctl("daemon-reload")
                systemctl("start", FEED)
                require(snapshot(unit, 16384, 0o600)[1] == ctx["unit_snap"][1],
                        "ROLLBACK_READBACK_FAILED")
        except BaseException as restore:
            rollback_error = {"type": type(restore).__name__, "error": str(restore)[:300]}
        failure["rollback_error"] = rollback_error
        failure["original_unit_restored"] = stop_attempted and rollback_error is None
        save(evidence, "FAILED_PREFIX.json", failure)
        raise
    finally:
        if producer_fd is not None:
            os.close(producer_fd)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--expected-config-sha256", required=True)
    p.add_argument("--expected-unit-sha256", required=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--expected-plan-sha256")
    p.add_argument("--previous-compensated-plan-sha256")
    a = p.parse_args()
    os.umask(0o077)
    if not a.apply:
        plan, ctx = prepare(a.config, a.expected_config_sha256, a.expected_unit_sha256,
                            a.previous_compensated_plan_sha256)
        print(json.dumps({"plan": plan, "plan_sha256": digest(plan), "observed": ctx["observed"],
                          "new_unit_utf8": ctx["next_unit"].decode()}, indent=2))
        return
    root = Path.home() / ".local/state/heptatrader/feed-capacity-repairs"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(root.resolve() == root and stat.S_IMODE(root.stat().st_mode) == 0o700,
            "PRIVATE_RECOVERY_DIRECTORY_REQUIRED")
    lock_path = root / "owner.lock"
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        regular(lock_path, 1024, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan, ctx = prepare(a.config, a.expected_config_sha256, a.expected_unit_sha256,
                            a.previous_compensated_plan_sha256)
        require(a.expected_plan_sha256 == digest(plan), "REVIEWED_PLAN_CHANGED")
        evidence = root / digest(plan)
        # A prior prefix, complete or unknown, requires explicit reconciliation.
        # Never repeat a service mutation based solely on a missing receipt.
        evidence.mkdir(mode=0o700)
        result = transaction(plan, ctx, evidence)
        print(json.dumps({"result": result, "evidence": str(evidence)}, indent=2))
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
