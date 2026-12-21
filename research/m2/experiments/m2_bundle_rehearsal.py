"""Assemble a disposable offline DISARM bundle. No board or service operations."""

import argparse
import ast
import io
import json
import secrets
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import m2_host_timing as hooks
import m2_restore_audit as audit
import m2_stock_match as stock_match
import m2_stop_candidate as stop_candidate
from m2_pack_posture import pack
from m2_readout import SOURCE_ID
from m2_restore_audit import require, sha

READERS = (
    "capture_reader",
    "consume_reader",
    "host_timing",
    "incident_reader",
    "page_reader",
    "pool_reader",
    "readout",
    "tick_reader",
    "voltage_reader",
    "window_reader",
)
ARTIFACT = "sketch.ino.elf-zsk.bin"


def traced(original, instrumented, name, owner):
    # Preserve the initial unbound callback until the capture owner is attached.
    plain = original.replace("def " + name + "(", "def _plain_" + name + "(", 1)
    signature, body = instrumented.split("\n", 1)
    guard = """if trace is None:
            with self.lock:
                trace=getattr(self,'_m2_trace',None)
                if trace is None: return self._plain_receive(raw)"""
    if name == "dispatch":
        plain = ""
        guard = "if trace is None or getattr(self.c,'_m2_published_trace',None) is not trace: return 0"
    return (
        (plain + "\n\n    " if plain else "")
        + signature
        + f"""
        import m2_host_timing as _hooks
        trace=getattr({owner},'_m2_trace',None)
        {guard}
        RX,TX=_hooks.RX,_hooks.TX
        PUBLISHED,DEFERRED,SENT=_hooks.PUBLISHED,_hooks.DEFERRED,_hooks.SENT
"""
        + body
    )


def host_files(
    patch, tx, *, segments=False, with_stages=False, compact=False, readout_wake=True
):
    ctrl, clock = [
        patch["python/" + k] for k in ("controller.py", "posture_cockpit.py")
    ]
    require((sha(ctrl), sha(clock)) == hooks.PINS["rt02"], "host version mismatch")
    ctrl = stop_candidate.controller(ctrl).decode()
    if readout_wake:
        ctrl = hooks.change(
            ctrl,
            "        self.stop_event = threading.Event()",
            "        from m2_host_timing import ReadoutSignal\n"
            "        self.stop_event = ReadoutSignal()",
        )
    clock = clock.decode()
    ctrl = hooks.change(
        ctrl,
        "            self._m2_fence.notify_terminal(self.bridge, payload)",
        "            self._m2_fence.notify_terminal(self.bridge, payload)\n            self._m2_terminal_returned = self.seq",
    )
    # A single-epoch diagnostic cannot continue through a recovery. The
    # policy's normal recovery handshake would bypass the traced timer.
    confirm = hooks.method(ctrl, "Controller", "_confirm_bridge_recovery_locked")
    ctrl = hooks.change(
        ctrl,
        confirm,
        """def _confirm_bridge_recovery_locked(self, fb, mode):
        self.stop_event.set()
        return False""",
    )
    rx = hooks.method(ctrl, "Controller", "receive")
    tx_method = hooks.method(clock, "IdleClock", "dispatch")
    observe, dispatch = hooks.instrument(rx, tx_method)
    observe = hooks.change(
        observe,
        "mark.outcome = PUBLISHED",
        "mark.outcome = PUBLISHED\n            self._m2_published_trace = trace",
    )
    ctrl = hooks.change(ctrl, rx, traced(rx, observe, "receive", "self"))

    def fenced(method, recording=False):
        result = hooks.change(
            method,
            "            c._send_motion_locked(fb,0,fb.targets)",
            """            c._m2_ticket=(threading.get_ident(),fb)
            try:
                c._send_motion_locked(fb,0,fb.targets)
            except c._m2_stopping:
                return 0
            finally:
                c._m2_ticket=None""",
        )

        if recording:
            # A pre-write cancellation has no send interval or command.
            result = hooks.change(
                result, "except c._m2_stopping:",
                "except c._m2_stopping:\n                mark.begin=0",
            )
        return result

    clock = hooks.change(
        clock,
        tx_method,
        traced(fenced(tx_method), fenced(dispatch, True), "dispatch", "self.c"),
    )
    sig = "def _send_motion_locked(self, fb, command_mode, target):"
    ctrl = hooks.change(
        ctrl,
        sig,
        sig
        + """
        if type(command_mode) is not int or command_mode != DISARM:
            raise RuntimeError('DISARM only')
        ticket=getattr(self,'_m2_ticket',None)
        if (not ticket or ticket[0]!=threading.get_ident() or ticket[1] is not fb
                or getattr(self,'bridge_recovery',None)):
            self.stop_event.set()
            raise self._m2_stopping('untracked dispatch or bridge recovery')
        self._m2_ticket=None""",
    )
    if compact:
        from m2_stock_compact import instrument

        ctrl = instrument(ctrl, inline=True)
    # Replace the old verifier with an unreachable one. Never stage a usable key.
    clock = hooks.change(clock, tx["reader"], sha(secrets.token_bytes(32)))
    clock = hooks.change(
        clock,
        tx["identity"],
        "offline-" + audit.candidate_pins(segments, with_stages)[1],
    )
    result = {"controller.py": ctrl.encode(), "posture_cockpit.py": clock.encode()}
    result["m2_stop_fence.py"] = (
        Path(__file__).with_name("m2_stop_fence.py").read_bytes()
    )
    extra = (
        (
            "segment_reader",
            "retry_board_reader",
            "terminal_reader",
            "ack_path",
            *(
                ["refusal_reader"]
                if with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot")
                else []
            ),
            *(["link_reader"] if with_stages in ("link", "query", "rx", "budget", "first", "slot") else []),
            *(
                ["startup_reader", "router_pair", "router_timing", "router_archive"]
                if with_stages in ("query", "rx", "budget", "first", "slot")
                else []
            ),
            *(["rx_reader", "rx_join"] if with_stages in ("rx", "budget", "first", "slot") else []),
            *(["budget_reader"] if with_stages in ("budget", "first", "slot") else []),
            *(["first_reader"] if with_stages in ("first", "slot") else []),
            *(["slot_profile", "slot_reader", "slot_match", "slot_drain"]
              if with_stages == "slot" else []),
            *(["stage_reader"] if with_stages else []),
        )
        if segments
        else ()
    )
    for module in READERS + extra:
        name = "m2_" + module + ".py"
        result[name] = Path(__file__).with_name(name).read_bytes()
    for key, blob in result.items():
        compile(blob, key, "exec")
        for node in ast.walk(ast.parse(blob)):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("m2_")
            ):
                require(node.module + ".py" in result, "missing module")
    return result


def service_files(stock, host):
    # The historical partial release backup omits the logger. Require the
    # separately pinned original, including it in the restore inventory.
    from m2_shadow_load import BASE

    stock["python/mouth_ipc.py"] = (BASE / "mouth_ipc.py").read_bytes()
    host["mouth_ipc.py"] = stop_candidate.mouth(stock["python/mouth_ipc.py"])
    stock["python/bridge_recovery.py"] = (BASE / "bridge_recovery.py").read_bytes()
    host["bridge_recovery.py"] = stop_candidate.recovery(
        stock["python/bridge_recovery.py"]
    )
    logger = "python/servo_feedback_log.py"
    stock[logger] = (BASE / "servo_feedback_log.py").read_bytes()
    host["servo_feedback_log.py"] = stop_candidate.servo_log(stock[logger])
    host["m2_stop_lifecycle.py"] = (
        Path(__file__).with_name("m2_stop_lifecycle.py").read_bytes()
    )
    host["posture_controller.py"] = stop_candidate.posture(
        stock["python/posture_controller.py"]
    )
    main = stop_candidate.owner_main(stock["python/main.py"])
    main = hooks.change(
        main.decode(), "access, voice, App)", "access, voice, App, trial=_m2_trial)"
    )
    # A disposable offline bundle must never start a device service by itself.
    host["main.py"] = (
        """if globals().get('_m2_trial') is None:
    raise RuntimeError('offline owner required')
"""
        + main
    ).encode()
    host["posture_cockpit.py"] = stop_candidate.defer_clock(host["posture_cockpit.py"])
    for name, blob in host.items():
        compile(blob, name, "exec")


def source_id(segments, with_stages=False):
    audit.candidate_pins(segments, with_stages)
    if with_stages == "slot":
        import m2_slot_profile

        return m2_slot_profile.STAMP
    if with_stages == "first":
        import m2_first_reader

        return m2_first_reader.STAMP
    if with_stages == "budget":
        import m2_budget_reader

        return m2_budget_reader.STAMP
    if with_stages == "rx":
        import m2_rx_reader

        return m2_rx_reader.STAMP
    if with_stages == "query":
        from m2_startup_reader import STAMP

        return STAMP
    if with_stages == "link":
        from m2_link_reader import STAMP

        return STAMP
    if with_stages == "refusal":
        from m2_refusal_reader import STAMP

        return STAMP
    if with_stages:
        from m2_stage_reader import STAMP

        return STAMP
    if segments:
        from m2_segment_reader import STAMP

        return STAMP
    return SOURCE_ID


def assemble(
    trial, candidate, binding, base, root, *, segments=False, with_stages=False
):
    stamp = source_id(segments, with_stages)
    tree_pin, image_pin = audit.candidate_pins(segments, with_stages)
    prior = audit.audit(
        trial, candidate, binding, segments=segments, with_stages=with_stages
    )
    raw = (trial / "transaction.json").read_bytes()
    tx = json.loads(raw)
    require(
        sha(raw) == audit.TRANSACTION,
        "transaction changed",
    )
    stock = audit.backup((trial / "release.tar.gz").read_bytes(), tx["before"])
    patch = audit.backup(
        (trial / "bench-files.tar.gz").read_bytes(),
        {k: tx["after"][k] for k in tx["names"]},
    )
    host = host_files(patch, tx, segments=segments, with_stages=with_stages)
    service_files(stock, host)
    meta = json.loads(stock[audit.META])
    require(
        json.loads((base / "manifest.json").read_bytes()) == meta
        and (base / "floor.fw").read_bytes() == stock[audit.FW],
        "different stock package",
    )
    for key, digest in meta["inputs"].items():
        if key.startswith("sketch/"):
            blob = (base / key).read_bytes()
            require(sha(blob) == digest, "base input mismatch")
            stock[key] = blob
    sketch = audit.tree(candidate / "sketch", tree_pin)
    image = (candidate / "build" / ARTIFACT).read_bytes()
    require(sha(image) == image_pin, "image mismatch")
    require(
        image.count(stamp) == 1 and sketch["sketch/sketch.ino"].count(stamp) == 1,
        "missing or ambiguous MCU source stamp",
    )
    work = root / "source"
    for key, data in (
        sketch
        | {"host/" + k: v for k, v in host.items()}
        | {"build/" + ARTIFACT: image}
    ).items():
        path = work / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    spec = {
        "host_files": {k: sha(v) for k, v in host.items()},
        "sketch_files": {k[7:]: sha(v) for k, v in sketch.items()},
        "artifacts": {ARTIFACT: {"sha256": sha(image)}},
    }
    (work / "manifest.json").write_text(json.dumps(spec))
    package = root / "package"
    pack(work, base, package)
    hashes = json.loads((package / "files.json").read_bytes())
    files = audit.backup((package / "candidate.tar.gz").read_bytes(), hashes)
    target, platform = audit.unpack_image(files[audit.FW])
    require(
        target == image_pin and platform == audit.unpack_image(stock[audit.FW])[1],
        "wrong runtime",
    )
    expected = meta["inputs"] | {
        "sketch/" + k: v for k, v in spec["sketch_files"].items()
    }
    require(
        json.loads(files[audit.META])
        == {"inputs": expected, "firmware_sha256": sha(files[audit.FW])},
        "different loader manifest",
    )
    paths = (
        set(prior["changed"] + prior["added"])
        | {audit.FW, audit.META}
        | {"python/" + k for k in host}
    )
    require(
        paths == files.keys()
        and all(files[k] == data for k, data in sketch.items() if k in files)
        and all(files["python/" + k] == v for k, v in host.items()),
        "package content",
    )
    planned = audit.inventory(
        tx["before"]
        | {
            k: sha(stock[k])
            for k in (
                "python/servo_feedback_log.py",
                "python/mouth_ipc.py",
                "python/bridge_recovery.py",
            )
        },
        meta["inputs"],
        files.keys() - stock.keys(),
    )
    # Import the capture entry from the packed bytes only, without application
    # startup, a device transport or the development tree on the module path.
    with tempfile.TemporaryDirectory(dir=root) as temp:
        for name in host:
            (Path(temp) / name).write_bytes(files["python/" + name])
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                "import sys;sys.path.insert(0,sys.argv[1]);import m2_capture_reader,m2_voltage_reader,m2_page_reader,m2_pool_reader"
                + (
                    ";import m2_router_archive,m2_first_reader,m2_rx_join,m2_readout,m2_slot_drain;assert m2_readout.stage_source('slot')==sys.argv[2].encode()"
                    if with_stages == "slot"
                    else ";import m2_router_archive,m2_first_reader,m2_rx_join,m2_readout;assert m2_readout.stage_source('first')==sys.argv[2].encode()"
                    if with_stages == "first"
                    else ";import m2_router_archive,m2_budget_reader,m2_rx_join,m2_readout;assert m2_readout.stage_source('budget')==sys.argv[2].encode()"
                    if with_stages == "budget"
                    else ";import m2_router_archive,m2_rx_reader,m2_rx_join,m2_readout;assert m2_readout.stage_source('rx')==sys.argv[2].encode()"
                    if with_stages == "rx"
                    else ";import m2_router_archive,m2_terminal_reader,m2_readout,m2_refusal_reader,m2_stage_reader;assert m2_readout.stage_source('query')==sys.argv[2].encode()"
                    if with_stages == "query"
                    else ";import m2_segment_reader,m2_terminal_reader,m2_readout,m2_refusal_reader,m2_stage_reader;assert m2_readout.link_reader().STAMP==sys.argv[2].encode()"
                    if with_stages == "link"
                    else ";import m2_segment_reader,m2_terminal_reader,m2_readout,m2_refusal_reader;assert m2_readout.refusal().STAMP==sys.argv[2].encode()"
                    if with_stages == "refusal"
                    else ";import m2_segment_reader,m2_terminal_reader,m2_readout,m2_stage_reader;assert m2_readout.stages().STAMP==sys.argv[2].encode()"
                    if with_stages
                    else ";import m2_segment_reader,m2_terminal_reader,m2_readout;assert m2_readout.segments().STAMP==sys.argv[2].encode()"
                    if segments
                    else ""
                ),
                temp,
                stamp.decode(),
            ],
            timeout=10,
            check=True,
        )
    return stock, stock | files, planned


def staged_fixture(trial, after, traced_mode=False):
    """Use only the known callback methods inside an in-memory bridge fixture."""
    from m2_stop_fence import AdmissionClosed, StopFence
    from verify_m2_host import Fixture

    fixture = Fixture(trial, "rt02", traced_mode)
    env = dict(fixture.c.receive.__globals__, DISARM=0)
    for owner, filename, cls, methods in (
        (
            fixture.c,
            "controller",
            "Controller",
            (
                "receive",
                "_plain_receive",
                "_send_motion_locked",
                "_m2_motion",
                "stop",
                "_m2_terminal",
            ),
        ),
        (
            fixture.timer,
            "posture_cockpit",
            "IdleClock",
            ("dispatch", "worker"),
        ),
    ):
        source = after["python/" + filename + ".py"].decode()
        for name in methods:
            body = hooks.method(source, cls, name)
            exec(compile(body, "<offline-rehearsal>", "exec"), env)  # noqa: S102 - transformed hash-pinned callbacks only
            setattr(type(owner), name, env[name])
    fixture.c._m2_fence = StopFence(fixture.c.stop_event)
    fixture.c._m2_stopping = AdmissionClosed
    return fixture


def check_host(trial, after):
    for traced_mode in (False, True):
        fixture = staged_fixture(trial, after, traced_mode)
        if traced_mode:
            fixture.c._m2_trace = fixture.trace
        for i in range(4):
            ns = 1_000_000_000 + i * 20_000_000
            fixture.receive(3000 + 2 * i, 100 + i * 20000, ns, 200)
            fixture.dispatch(ns + 1000)
        require(
            len(fixture.sent) == (4 if traced_mode else 0)
            and all(r[2] == 0 for r in fixture.sent),
            "bad DISARM sequence",
        )
        with fixture.lock:
            for mode in (True, 1, 2, 3):
                try:
                    fixture.c._send_motion_locked(fixture.c.feedback, mode, ())
                except RuntimeError as exc:
                    require(str(exc) == "DISARM only", "wrong refusal")
                else:
                    raise ValueError("unexpected motion")
        if traced_mode:
            events = hooks.decode(fixture.trace.seal())
            require(
                [r.outcome for r in events] == [hooks.PUBLISHED, hooks.SENT] * 4,
                "wrong callback trace",
            )


# Only run inside a private temporary directory initialized below. No receiver,
# service process, installation path or device launcher is used.
WRITER = r"""
from pathlib import Path
import json,os,sys
plan=json.loads(Path("steps.json").read_bytes())
for i, (name,src) in enumerate(plan):
    dst=Path("mock")/name
    if src is None:
        dst.unlink()
    else:
        with Path("part").open("xb") as out:
            out.write(Path(src).read_bytes())
            out.flush()
            os.fsync(out.fileno())
        if i==int(sys.argv[1]):os._exit(72)
        os.replace("part",dst)
    if i==int(sys.argv[2]):os._exit(73)
"""


def snapshot(root):
    files = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), "unexpected link")
        if path.is_file():
            require(path.stat().st_nlink == 1, "unexpected alias")
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    return files


# Pin from the 2026-12-07 transaction. This archive contains an older sketch
# and application. Only the four named, independently matched inputs may fill
# holes in the later DISARM baseline.
ARCHIVE_SHA = "28be9d34a90eb1a36d52bed18e9e0ec247d8e79be8d9c0488d2dda2525564020"
SUPPLEMENT = frozenset(
    (
        "provenance/toolchain.json",
        "tools/verify-elf.py",
        "tools/prepare-ai-sketch.py",
        "tools/prepare-bridge.py",
    )
)


def select_inputs(blob, regular):
    found = {}
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as backup:
        for item in backup:
            key = item.name.removeprefix("./")
            if key not in SUPPLEMENT:
                continue
            require(
                key not in found and item.isreg() and 0 < item.size <= 1048576,
                "invalid supplement " + key,
            )
            data = backup.extractfile(item).read()
            require(sha(data) == regular[key], "wrong supplement " + key)
            found[key] = data
    require(found.keys() == SUPPLEMENT, "incomplete supplement")
    return found


def complete_baseline(
    before, after, expected, archive, *, segments=False, with_stages=False
):
    require(
        sha(json.dumps(expected, sort_keys=True, separators=(",", ":")).encode())
        == (stock_match.inventory_pin(segments, with_stages)),
        "wrong release inventory",
    )
    regular = expected["regular"]
    require(
        before.keys() == regular.keys() - SUPPLEMENT
        and after.keys() == before.keys() | set(expected["absent"]),
        "wrong baseline scope",
    )
    require(
        all(sha(data) == regular[k] for k, data in before.items()),
        "wrong baseline bytes",
    )
    archive = archive.absolute()
    blob = stock_match.read(archive.parent, archive.name, 100 * 1024**2)
    require(
        blob is not None and sha(blob) == ARCHIVE_SHA,
        "unrecognized supplemental archive",
    )
    extra = select_inputs(blob, regular)
    return before | extra, after | extra


def disk_cases(before, after, expected=None, *, segments=False, with_stages=False, include_lease=False):
    """Kill writers at file boundaries. Only our own temporary trees are touched."""
    require(before.keys() <= after.keys(), "missing original")
    names = sorted(k for k in after if before.get(k) != after[k])
    for k in after:
        p = Path(k)
        require(
            not p.is_absolute()
            and ".." not in p.parts
            and p.as_posix() == k
            and len(p.parts) > 1,
            "unsafe mock path",
        )
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        for phase, values in (("stock", before), ("new", after), ("mock", before)):
            for key, data in values.items():
                dest = base / phase / key
                dest.parent.mkdir(exist_ok=True, parents=True)
                dest.write_bytes(data)

        def verify_stock():
            if expected is not None:
                observed = stock_match.release(
                    (base / "mock").resolve(),
                    expected,
                    segments=segments,
                    with_stages=with_stages,
                    include_lease=include_lease,
                )
                audit.check_inventory(expected, observed)

        verify_stock()

        def run(keys, restore=False, partial=-1, stop=-1):
            plan = [
                (k, ("stock/" + k if k in before else None) if restore else "new/" + k)
                for k in keys
            ]
            (base / "steps.json").write_text(json.dumps(plan))
            code = subprocess.run(
                [sys.executable, "-I", "-B", "-c", WRITER, str(partial), str(stop)],
                cwd=base,
                timeout=30,
                check=False,  # Nonzero exit is the injected interruption.
            ).returncode
            require(
                code == (72 if partial >= 0 else 73 if stop >= 0 else 0),
                "unexpected writer exit",
            )
            part = base / "part"
            if partial >= 0:
                require(
                    part.read_bytes() == after[keys[partial]], "incomplete mock staging"
                )
                part.unlink()
            require(not part.exists(), "unexpected staging residue")
            return snapshot(base / "mock")

        cases = 0
        for idx in range(len(names)):
            for partial in (True, False):
                actual = run(names, partial=idx) if partial else run(names, stop=idx)
                n = idx + int(not partial)
                require(
                    actual == before | {k: after[k] for k in names[:n]},
                    "unexpected interrupted state",
                )
                order = audit.recovery_order(before, after, actual)
                if order:
                    cut = len(order) // 2
                    actual = run(order, True, stop=cut)
                    require(
                        actual
                        == audit.apply_prefix(
                            before,
                            before | {k: after[k] for k in names[:n]},
                            order,
                            cut + 1,
                        ),
                        "unexpected restore prefix",
                    )
                retry = audit.recovery_order(before, after, actual)
                require(run(retry, True) == before, "stock mismatch after resume")
                verify_stock()
                cases += 1
        return cases


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("trial", "candidate", "binding", "base"):
        p.add_argument(key, type=Path)
    p.add_argument(
        "--stock-archive",
        type=Path,
        help="Pin and verify all 100 originals before and after each mock recovery",
    )
    p.add_argument("--segments", action="store_true")
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--with-stages", action="store_true")
    modes.add_argument(
        "--with-refusal",
        dest="with_stages",
        action="store_const",
        const="refusal",
        help="Include both early timing and first primary refusal timing",
    )
    modes.add_argument(
        "--with-link",
        dest="with_stages",
        action="store_const",
        const="link",
        help="Include both timing pages and lock-scoped link checks",
    )
    modes.add_argument(
        "--with-query",
        dest="with_stages",
        action="store_const",
        const="query",
        help="Include startup preflight and Router history review",
    )
    modes.add_argument(
        "--with-rx", dest="with_stages", action="store_const", const="rx",
        help="Include boot-bound RX cycle snapshots and refusal correlation",
    )
    modes.add_argument(
        "--with-budget", dest="with_stages", action="store_const", const="budget",
        help="include J1 full-run readiness timing and X1 diagnostics",
    )
    modes.add_argument(
        "--with-first", dest="with_stages", action="store_const", const="first",
        help="include J2 first-refusal timing and J1 full-run diagnostics",
    )
    modes.add_argument(
        "--with-slot", dest="with_stages", action="store_const", const="slot",
        help="include C3 late command window, J2 and terminal-first inspection",
    )
    args = p.parse_args()
    if args.with_stages and not args.segments:
        p.error("timing pages require --segments")
    if args.segments and not args.stock_archive:
        p.error("--segments requires --stock-archive")
    with tempfile.TemporaryDirectory() as folder:
        before, after, inventory = assemble(
            args.trial,
            args.candidate,
            args.binding,
            args.base,
            Path(folder),
            segments=args.segments,
            with_stages=args.with_stages,
        )
        if args.stock_archive:
            before, after = complete_baseline(
                before,
                after,
                inventory,
                args.stock_archive,
                segments=args.segments,
                with_stages=args.with_stages,
            )
        check_host(args.trial, after)
        print(
            json.dumps(
                {
                    "changed": sorted(k for k in after if before.get(k) != after[k]),
                    "expected_inventory": inventory,
                    "memory_cases": audit.rehearse(before, after),
                    "temporary_disk_cases": disk_cases(
                        before,
                        after,
                        inventory if args.stock_archive else None,
                        segments=args.segments,
                        with_stages=args.with_stages,
                    ),
                    "local_originals": len(before),
                    "local_full_inventory_checked": bool(args.stock_archive),
                    "supplemental_archive_sha256": ARCHIVE_SHA
                    if args.stock_archive
                    else None,
                    "board_inventory_verified": False,
                    "hardware_clearance": False,
                    "runtime_identity_verified": False,
                    "expected_mcu_source": source_id(
                        args.segments, args.with_stages
                    ).decode(),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
