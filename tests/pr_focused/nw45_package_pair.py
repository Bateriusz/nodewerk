"""Disposable Windows package-only qualification. No device or capture entry."""
import json
import os
from pathlib import Path
import shutil
import sys
import time
import threading
from types import FunctionType

ROOT = Path(__file__).resolve().parents[2]
NODE = "tests/pr_focused/nw45_package_pair.py::test_relief_package_pair"
ROLE = "nw45-package-pair-v1"


def stock():
    sys.path.insert(0, str(ROOT / "tools/ci/pr_focused"))
    import nw45_relief_native
    return nw45_relief_native


def admission(api):
    ctx = api.focused.focused_context(NODE)
    api.need(ctx["selector"] == NODE and
             api.focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [NODE],
             "expected the package-only singleton")
    return ctx


def bind_programs(fn):
    bound = FunctionType(fn.__code__, dict(fn.__globals__, SELECTOR=NODE),
                         fn.__name__, fn.__defaults__, fn.__closure__)
    bound.__kwdefaults__ = fn.__kwdefaults__
    return bound


def worker(packet):
    api = stock()
    ctx = admission(api)
    request = api.focused.read(packet)
    api.need(request["context"] == ctx and request["mode"] == "packages",
             "wrong package request")
    start = request["start"]
    scratch = packet.parent
    runtime = scratch / "native"
    runtime.mkdir()
    tools, helper = api.stage_tools(runtime, scratch / "setup", ctx, start)
    transition = time.monotonic()
    api.need(transition < start + api.SETUP - 20, "late setup")
    end = min(start + api.SETUP + api.PREPARE - 20, transition + api.PREPARE - 20)
    marker = scratch / "phase.tmp"
    marker.write_text(str(end), encoding="ascii")
    marker.rename(scratch / "prepare.end")
    job = scratch / "programs.json"
    api.save(job, dict(out=str(scratch), scratch=str(runtime), context=ctx,
                       prepared_runtime=(start, tools, helper), expires=end))
    bind_programs(api.prepare_programs)(job)
    files = tools["files"]
    active = {"nw02": helper, "dxc": files["dxc.exe"],
              **{name: files[name] for name in api.focused.DXC_FILES[1:]}}
    version = api.compiler.query_dxc_version(active["dxc"]["path"])
    api.need(version == "1.8.2407.7", "unexpected DXC recheck")
    api.guard.verify_tools(active, api.guard.Deadline(end, "package tool recheck"))
    api.save(scratch / "verified.json", dict(version=version, tools=active, sdk=tools["windows_sdk_version"]))
    api.need(time.monotonic() < end, "late package preparation")


def check_pair(api, scratch):
    models, results = [], {}
    for arm in api.observer.ENSEMBLE:
        root = scratch / "programs" / arm
        path = root / "scene.nwp"
        api.need(0 < path.stat().st_size <= api.LIMIT, "invalid package size")
        raw = path.read_bytes()
        model = api.nwp.decode_package(raw, allow_dev=False)
        roles = json.loads((root / "roles.json").read_bytes())
        api.need(tuple(s.entry_point for s in model.shaders) == api.observer.ENTRIES
                 and len(roles) == 4, "unexpected shader roster")
        for slot, (row, shader) in enumerate(zip(roles, model.shaders, strict=True), 1):
            api.need((row["slot"], row["entry"], row["dxil_sha256"]) ==
                     (slot, shader.entry_point, api.sha256(shader.blob).hexdigest()),
                     "unbound shader role")
        models.append(model)
        results[arm] = dict(sha256=api.sha256(raw).hexdigest(), roles=roles, decoded=True)
    api.require_pair(*models)
    try:
        api.require_pair(models[0], models[0])
    except ValueError as exc:
        if "source pair changed a peer or did not change its primary" not in str(exc):
            raise
    else:
        raise ValueError("duplicate ordinary arm accepted")
    return results


def supervise(stop, family, marker, setup_end, prepare):
    # Cancel the enclosing Windows Job even when a nested probe stops returning.
    try:
        cutoff = setup_end
        preparing = False
        while not stop.is_set():
            if not preparing and marker.exists():
                end = float(marker.read_text(encoding="ascii"))
                if not 0 < end <= setup_end + prepare:
                    raise ValueError("invalid phase cutoff")
                cutoff = end
                preparing = True
            left = cutoff - time.monotonic()
            if left <= 0:
                family.fail("packages", "phase-timeout", "prepare" if preparing else "setup")
                return
            stop.wait(min(.05, left))
    except BaseException as exc:
        family.fail("packages", "phase-monitor", str(exc))


def produce(tmp_path):
    api = stock()
    ctx = admission(api)
    start = time.monotonic()
    scratch = tmp_path.resolve() / "package-only"
    scratch.mkdir(mode=0o700)
    packet = scratch / "request.json"
    api.save(packet, dict(context=ctx, start=start, mode="packages"))
    limit = api.SETUP + api.PREPARE
    owner = api.runner_budget.OwnedBuilds(limit - 20, 120, limit - 20, 20,
                                          hard_end=start + limit)

    def launch(slots, family):
        stop = threading.Event()
        monitor = threading.Thread(target=supervise, args=(
            stop, family, scratch / "prepare.end", start + api.SETUP - 20, api.PREPARE))
        monitor.start()
        try:
            return api.process(owner, family, "packages",
                               [sys.executable, "-IB", Path(__file__).resolve(), "packages", packet],
                               directory=ROOT, logs=None, slots=slots)
        finally:
            stop.set()
            monitor.join(timeout=1)
            api.need(not monitor.is_alive(), "phase monitor did not retire")

    api.runner_budget.run_independent_owned(
        [("packages", "relief-packages", launch)], owner=owner).require_success()
    seal = api.guard.Deadline(min(time.monotonic() + api.SEAL, start + limit + api.SEAL),
                              "package-only evidence")
    verified = api.focused.read(scratch / "verified.json")
    api.guard.verify_tools(verified["tools"], seal)
    results = seal.call("decode and compare neutral packages", check_pair, api, scratch)
    parent = ROOT / "build/pr-focused"
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / ".nw45-package-pair"
    stage.mkdir()
    for arm, result in results.items():
        dest = stage / (arm + ".nwp")
        seal.call("retain " + arm, shutil.copyfile, scratch / "programs" / arm / "scene.nwp", dest)
        api.need(api.native.digest(dest) == result["sha256"], "changed package")
    api.guard.seal(stage / "receipt.json", dict(identity=ctx, packages=results,
                   dxc=verified["version"], sdk=verified["sdk"], tool_hashes={k: v["sha256"] for k, v in
                   verified["tools"].items()}, duplicate_refused=True), seal)
    api.focused.seal(stage, ROLE, ctx, seal)
    dest = parent / "evidence" / ROLE
    dest.parent.mkdir(exist_ok=True)
    seal.remaining("publish package evidence")
    stage.rename(dest)
    try:
        seal.remaining("confirm package evidence publication")
    except BaseException:
        dest.rename(stage)
        raise


def test_relief_package_pair(tmp_path, capsys):
    with capsys.disabled():
        produce(tmp_path)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "packages":
        raise SystemExit("expected packages request")
    worker(Path(sys.argv[2]))
