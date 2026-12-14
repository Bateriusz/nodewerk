"""Frozen geometric observations and raw stock RGBA32F receipt checks."""
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import PureWindowsPath
from struct import pack, unpack_from

from nw45_point_shadow_native import require_session
from observations import source_observations
from package_proof import COMPACT, FHD, need
from source_inputs import HERE

TICKS = {"analytic": (41738,41739,166956,187826), "analytic-linked": (0,146088), "finite-far": (41739,)}
SESSION_LIMITS = {"analytic": 40, "analytic-linked": 50, "finite-far": 25}
FRAMES = sum(len(ticks) for ticks in TICKS.values())
OBSERVATIONS_SHA = "13c7af0fe16020c99f283297824ca4948e3ba23162488777e55b2440cb6cc0fb"
BLACK_RGBA = pack("<4f",0,0,0,1)


def extent(arm):
    return FHD if arm == "analytic-linked" else COMPACT


def expected_rows(paths):
    frozen = (HERE / "observations.json").read_bytes()
    need(sha256(frozen).hexdigest() == OBSERVATIONS_SHA, "frozen observations changed")
    frozen = json.loads(frozen)
    derived = source_observations(paths)
    for key in ("analytic", "finite-far"):
        for actual, expected in zip(derived[key], frozen[key], strict=True):
            if expected["hit"] is not None:
                need(actual["hit"] is not None and actual["hit"][1:] == expected["hit"][1:]
                     and isclose(actual["hit"][0], expected["hit"][0], rel_tol=0, abs_tol=2e-8),
                     "portable inverse-projection depth or owner changed")
                actual["hit"][0] = expected["hit"][0]
    actual = derived["near_unclipped"]
    expected = frozen["near_unclipped"]
    need(actual[1:] == expected[1:] and isclose(actual[0],expected[0],rel_tol=0,abs_tol=2e-8),
         "near counterexample identity changed")
    derived["near_unclipped"][0] = expected[0]
    need(derived == frozen, "source, exact phase, tap address or desktop margin changed")
    return frozen


def sample_frame(path, arm, selected):
    width,height = extent(arm)
    active = width//2
    raw = path.read_bytes()
    stride = 16*width
    need(len(raw) == stride*height, "raw frame has the wrong extent")
    bar = (height-active)//2
    opaque_black = BLACK_RGBA*(width*bar)
    need(raw[:stride*bar] == raw[-stride*bar:] == opaque_black, "nonopaque or nonblack fitted bars")
    observed = []
    for item in selected:
        x,y = item["pixel"]
        rgba = unpack_from("<4f",raw,16*(x+width*y))
        want = item["rgb8"]
        need(rgba[3] == 1 and (all(v == 0 for v in rgba[:3]) if want == [0,0,0]
                             else all(abs(v*255-c) <= 2 for v,c in zip(rgba[:3],want,strict=True))),
             f"unexpected {arm} color at {x},{y}: {rgba}, expected {want}")
        observed.append({"pixel": item["pixel"], "rgba": list(rgba)})
    return {"sha256": sha256(raw).hexdigest(), "samples": observed, "black_bars": 2*width*bar}


def observations(folder, expected):
    return {arm: {str(tick): sample_frame(folder/arm/f"tick_{tick}.rgba32f", arm,
                [row for row in expected[arm] if row["tick"] == tick]) for tick in ticks}
            for arm,ticks in TICKS.items()}


def verify_sessions(frames, receipt, bound, models, *, capture_limit):
    need(len(receipt["sessions"]) == len(TICKS) and receipt["frames_submitted"] == receipt["frames_captured"] == FRAMES,
         "missing or extra serial session or frame")
    need({p.name for p in frames.iterdir()} == set(TICKS), "unexpected captured arm")
    reader = PureWindowsPath(bound["tools"]["reader"]["path"])
    producer = reader.parent.parent / "evidence"
    previous_end = 0
    duration = receipt["capture_window_seconds"]
    need(type(duration) in (float,int) and 0 < duration <= capture_limit, "foreign absolute capture window")
    for (arm,ticks),session in zip(TICKS.items(),receipt["sessions"],strict=True):
        folder = producer / "frames" / arm
        package = producer / "packages" / (arm+".nwp")
        width,height = extent(arm)
        argv = [str(reader),"--package",str(package),"--session","--allow-software-adapter",
                "--width",str(width),"--height",str(height),"--stats-json",str(folder/"stats.json"),
                "--capture-dir",str(folder),"--validation","--software-adapter-only"]
        filenames = tuple(f"tick_{tick}.rgba32f" for tick in ticks)
        need(session["command"] == argv and [frame["file"] for frame in session["captures"]]
             == [str(folder/name) for name in filenames] and type(session["return_code"]) is int,
             "unexpected native command, reader exit, or absolute frame capture path")
        start,cutoff,end = receipt["session_times"][arm]
        need(all(type(v) in (float,int) for v in (start,cutoff,end)) and previous_end <= start < end <= cutoff <= duration
             and isclose(cutoff,min(duration,start+SESSION_LIMITS[arm]),abs_tol=1e-8,rel_tol=0),
             "foreign overlapping session or clipped cutoff")
        previous_end = end
        stats = json.loads((frames/arm/"stats.json").read_bytes())
        need(stats["adapter_identity_queried"] is True and stats["adapter_is_software"] is True,
             "reader did not query selected software adapter")
        need(stats["frame_instructions"] == [op.opcode for op in models[arm].frame]
             and all(type(stats[k]) in (int,float) and isfinite(stats[k]) and stats[k] >= 0
                     for k in ("runtime_cpu_submit_ms","runtime_gpu_ms","engine_resource_bytes",
                               "peak_engine_resource_bytes","engine_descriptor_count"))
             and all(type(row["milliseconds"]) in (int,float) and isfinite(row["milliseconds"]) and row["milliseconds"] >= 0
                     for row in stats["runtime_pass_timings"]), "foreign frame schedule or nonfinite reader statistics")
        info = receipt["packages"][arm]
        require_session(frames/arm,session,original=info,final=info,extent=(width,height),ticks=ticks,
                        filenames=filenames,adapter=receipt["adapter"],linear_rgb=True)
