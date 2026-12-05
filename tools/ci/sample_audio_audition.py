"""Render only approved, editable sample scores; never accepts a reference recording."""
import argparse
import csv
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import audio_trajectory as trajectory

TRACKS = ("nw24", "nw25", "nw26")
SHARED = (".github/workflows/sample-audio-audition.yml", "tools/ci/sample_audio_audition.py",
          "tests/test_ci_sample_audio_audition.py", "tools/audio_trajectory.py",
          "fixtures/audio/offline.cpp", "src/player/clock_provider.h")
HASH = re.compile(r"[a-f0-9]{64}")


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def require(ok, message):
    if not ok:
        raise ValueError(message)


def select(changes, registered):
    selected = set()
    for path in changes:
        for track in TRACKS:
            if path.startswith(f"productions/{track}/"):
                require(track in registered, f"missing audition contract for {track}")
                selected.add(track)
        if path in SHARED or path.startswith("src/audio/"):
            selected.update(registered)
    require(selected, "no registered audition matches the triggering change")
    return sorted(selected)


def expected_plan(event, merge_sha):
    pr = event["pull_request"]
    repo = event["repository"]["full_name"]
    require(pr["base"]["ref"] == "main" and pr["base"]["repo"]["full_name"] == repo
            and pr["head"]["repo"]["full_name"] == repo, "not a same-repository PR to main")
    event_base, head = pr["base"]["sha"], pr["head"]["sha"]
    require(all(isinstance(x, str) and re.fullmatch(r"[a-f0-9]{40}", x)
                for x in (event_base, head, merge_sha)), "invalid source identity")
    parents = git("show", "-s", "--format=%P", merge_sha).decode().split()
    require(len(parents) == 2 and parents[1] == head,
            "synthetic merge does not have the exact PR head as its second parent")
    base = parents[0]
    # GitHub can report the PR's original base in the event while the trusted
    # runner merge already has a later main as its first parent. Accept only a
    # forward movement on the authenticated target branch, never an arbitrary
    # ancestor merged through a side branch or a wrong/ahead advertised base.
    main_history = git("rev-list", "--first-parent", "refs/remotes/origin/main").decode().splitlines()
    require(base in main_history, "synthetic merge first parent is not on origin/main")
    require(event_base in main_history and main_history.index(event_base) >= main_history.index(base),
            "event base is not on main at or before the synthetic merge base")
    require(git("rev-parse", "HEAD").decode().strip() == head, "not at event PR head")
    paths = git("diff", "--no-renames", "--name-only", "-z", base, merge_sha).decode().split("\0")
    registered = [t for t in TRACKS if (ROOT / "productions" / t / "audition.v1.json").is_file()]
    return {"base": base, "event_base": event_base, "head": head, "merge": merge_sha,
            "tree": git("rev-parse", "HEAD^{tree}").decode().strip(),
            "tracks": select(paths, registered)}


def digest_file(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_contract(folder):
    config = json.loads((folder / "audition.v1.json").read_bytes())
    require(set(config) == {"version", "manifest", "frames", "nwas_sha256", "pcm_sha256"}
            and type(config["version"]) is int and config["version"] == 1, "invalid audition contract")
    require(isinstance(config["manifest"], str) and
            re.fullmatch(r"(score/)?[a-z0-9_]+\.song\.json", config["manifest"]), "invalid manifest path")
    require(type(config["frames"]) is int and 0 < config["frames"] <= trajectory.MAX_FRAMES
            and HASH.fullmatch(config["nwas_sha256"]) and HASH.fullmatch(config["pcm_sha256"]),
            "invalid approved score/PCM contract")
    return config


def verify_wav(path, config):
    # The stock offline writer emits a 44-byte PCM16 header and no metadata.
    require(path.stat().st_size == 44 + 4 * config["frames"], "unexpected WAV chunks or trailing bytes")
    with wave.open(str(path), "rb") as wav:
        require((wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes()) ==
                (48000, 2, 2, config["frames"]), "unexpected WAV clock or sample count")
        digest, nbytes = hashlib.sha256(), 0
        while data := wav.readframes(262144):
            digest.update(data)
            nbytes += len(data)
        require(nbytes == config["frames"] * 4 and digest.hexdigest() == config["pcm_sha256"],
                "WAV is not the approved PCM")


def verify_plan(path, frames):
    with path.open(newline="") as f:
        r = csv.reader(f)
        require(next(r, None) == ["frame", "tick", "sample"], "bad frame-plan header")
        for i, t in enumerate(range(0, frames, 800)):
            require(next(r, None) == [str(i), str(t), str(t)], "incorrect frame-plan row")
        require(next(r, None) is None, "extra frame-plan row")


def compile_payload(folder, spec):
    manifest = folder / spec["manifest"]
    require(manifest.resolve().is_relative_to(folder.resolve()), "manifest escapes production")
    def peer(name, limit):
        path = manifest.parent / name
        require(not path.is_symlink() and path.stat().st_size <= limit, "invalid trajectory peer")
        return json.loads(path.read_bytes())
    payload = trajectory.compile_authored(json.loads(manifest.read_bytes()), peer)
    require(hashlib.sha256(payload).hexdigest() == spec["nwas_sha256"] and
            trajectory.inspect_nwas(payload)["duration_ticks"] == spec["frames"], "not the approved score")
    return manifest, payload


def render(track, offline, delivery, provenance):
    folder = ROOT / "productions" / track
    spec = read_contract(folder)
    manifest, payload = compile_payload(folder, spec)
    out = delivery / track
    out.mkdir()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        score = tmp / "score.nwas"
        score.write_bytes(payload)
        first = None
        durations = []
        for label in ["first", "repeat"]:
            wav, plan = tmp / f"{label}.wav", tmp / f"{label}.csv"
            start = time.monotonic()
            result = subprocess.run([offline, score, wav, plan], check=True, text=True, capture_output=True)
            durations.append(round(time.monotonic() - start, 3))
            require(result.stdout.splitlines() == ["NWAS_V4_CLIPPED_SAMPLES=0"], "nonzero or missing clip count")
            verify_wav(wav, spec)
            verify_plan(plan, spec["frames"])
            hashes = digest_file(wav), digest_file(plan)
            if first is None:
                first = hashes
            else:
                require(hashes == first, "repeated native WAV or frame plan differs")
        shutil.copyfile(wav, out / "candidate.wav")
    shutil.copyfile(folder / "README.md", out / "README.md")
    receipt = {**provenance, "track": track, "manifest": manifest.relative_to(ROOT).as_posix(),
               "nwas_sha256": spec["nwas_sha256"], "nwas_bytes": len(payload),
               "frames": spec["frames"], "rate": 48000, "channels": 2, "bits": 16,
               "pcm_sha256": spec["pcm_sha256"], "wav_sha256": first[0], "frame_plan_sha256": first[1],
               "readme_sha256": digest_file(out / "README.md"), "clipped_samples": 0,
               "native_render_seconds": durations}
    (out / "receipt.json").write_text(json.dumps(receipt, sort_keys=True, indent=2)+"\n")
    return receipt


def verify_delivery(delivery, provenance):
    require(set(p.name for p in delivery.iterdir()) == set(provenance["tracks"]),
            "downloaded artifact contains foreign or missing tracks")
    for track in provenance["tracks"]:
        folder = ROOT / "productions" / track
        spec = read_contract(folder)
        out = delivery / track
        require(out.is_dir() and not out.is_symlink() and
                set(p.name for p in out.iterdir()) == {"receipt.json","candidate.wav","README.md"}
                and all(p.is_file() and not p.is_symlink() for p in out.iterdir()),
                "downloaded artifact has missing or unapproved files")
        report = json.loads((out / "receipt.json").read_bytes())
        _, payload = compile_payload(folder, spec)
        expected = {**provenance, "nwas_bytes": len(payload), "track": track,
                    "manifest": (folder / spec["manifest"]).relative_to(ROOT).as_posix(),
                    "nwas_sha256": spec["nwas_sha256"], "frames": spec["frames"],
                    "rate": 48000, "channels": 2, "bits": 16, "pcm_sha256": spec["pcm_sha256"],
                    "wav_sha256": digest_file(out / "candidate.wav"),
                    "readme_sha256": digest_file(folder / "README.md"), "clipped_samples": 0}
        plan_sha = hashlib.sha256(b"frame,tick,sample\n")
        for i, t in enumerate(range(0, spec["frames"], 800)):
            plan_sha.update(f"{i},{t},{t}\n".encode("ascii"))
        expected["frame_plan_sha256"] = plan_sha.hexdigest()
        require(set(report) == set(expected) | {"native_render_seconds"}
                and all(report.get(k) == v for k,v in expected.items()), "wrong source/run/PCM receipt")
        times = report["native_render_seconds"]
        require(type(times) is list and len(times) == 2 and
                all(type(t) in (float,int) and math.isfinite(t) and t >= 0 for t in times),
                "invalid native timing receipt")
        require(digest_file(out / "README.md") == expected["readme_sha256"], "downloaded instructions differ")
        verify_wav(out / "candidate.wav", spec)
        print(f"Verified downloaded {track}: {spec['frames']} stereo frames; {spec['pcm_sha256']}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", type=Path, required=True)
    parser.add_argument("--merge", required=True)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--attempt", type=int, required=True)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--offline", type=Path)
    operation.add_argument("--verify-downloaded", action="store_true")
    parser.add_argument("--out", required=True, type=Path)
    a = parser.parse_args()
    require(a.run_id > 0 and a.attempt > 0, "missing run identity")
    plan = expected_plan(json.loads(a.event.read_bytes()), a.merge)
    git("diff", "--exit-code", "HEAD", "--")
    provenance = {**plan, "run_id": a.run_id, "run_attempt": a.attempt}
    if a.verify_downloaded:
        verify_delivery(a.out, provenance)
        return
    a.out.mkdir(exist_ok=False)
    for t in plan["tracks"]:
        receipt = render(t, a.offline.resolve(strict=True), a.out,
                         provenance)
        print(json.dumps(receipt, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
