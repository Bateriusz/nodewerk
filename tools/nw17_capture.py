#!/usr/bin/env python3
"""Capture matched frames through one persistent Studio host per mode."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
from threading import Thread


def frame_request(value: str) -> tuple[str, int]:
    command = "seek" if value.startswith("seek:") else "render"
    digits = value.removeprefix("seek:")
    if not digits.isascii() or not digits.isdecimal() or len(digits) > 20 or int(digits) >= 1 << 64:
        raise argparse.ArgumentTypeError("expected an unsigned tick or seek:TICK")
    return command, int(digits)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def capture(host: Path, package: Path, out: Path, requests: list[tuple[str, int]],
            *, profile_gpu_stages: bool = False) -> None:
    host, package, out = host.resolve(strict=True), package.resolve(strict=True), out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    stats = out / "current-stats.json"
    replies: Queue[str | None] = Queue()
    frames = []
    gpu_rows: list[str] = []
    with (out / "runtime-stderr.txt").open("w", encoding="utf-8") as stderr:
        process = subprocess.Popen(
            [str(host), "--package", str(package), "--session", "--capture-dir", str(out),
             "--stats-json", str(stats), *(["--profile-gpu-stages"] if profile_gpu_stages else [])],
            text=True, encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=stderr,
        )
        assert process.stdin is not None and process.stdout is not None
        stream = process.stdout

        def listen() -> None:
            try:
                for line in stream:
                    replies.put(line)
            finally:
                replies.put(None)

        def receive() -> dict:
            while True:
                try:
                    line = replies.get(timeout=180)
                except Empty as exc:
                    raise RuntimeError("preview host did not report a result within 180 seconds") from exc
                if line is None:
                    raise RuntimeError("preview host ended before acknowledging the request")
                if line.startswith("NW_GPU_STAGE_V1="):
                    gpu_rows.append(line.rstrip("\r\n"))
                    continue
                return json.loads(line)

        def send(command: str) -> None:
            process.stdin.write(command + "\n")
            process.stdin.flush()

        Thread(target=listen, daemon=True).start()
        try:
            ready = receive()
            package_digest = digest(package)
            if ready.get("event") != "ready" or ready.get("package_sha256") != package_digest:
                raise RuntimeError(f"unexpected session identity: {ready}")
            for number, (action, tick) in enumerate(requests):
                stats.unlink(missing_ok=True)
                rows_start = len(gpu_rows)
                send(f"{action} {tick}")
                response = receive()
                if response.get("event") != "rendered" or response.get("ok") is not True or response.get("tick") != tick:
                    raise RuntimeError(f"capture request {number} failed: {response}")
                image = out / f"{number:04d}-{tick}.rgba32f"
                (out / f"tick_{tick}.rgba32f").rename(image)
                timings = out / f"{number:04d}-{tick}.json"
                shutil.copyfile(stats, timings)
                frame_gpu_rows = gpu_rows[rows_start:]
                if profile_gpu_stages and not any(",frame," in row for row in frame_gpu_rows):
                    raise RuntimeError(f"capture request {number} did not report a GPU timestamp interval")
                frames.append({"request": action, "tick": tick,
                               "image": image.name, "image_sha256": digest(image),
                               "stats": timings.name, "stats_sha256": digest(timings),
                               "gpu_stage_rows": frame_gpu_rows})
            send("quit")
            if process.wait(timeout=30) != 0:
                raise RuntimeError("preview host exited unsuccessfully")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=30)
            process.stdin.close()
            process.stdout.close()
    stats.unlink(missing_ok=True)
    (out / "capture.json").write_text(json.dumps({
        "format": "nw17-matched-capture-v1", "host_sha256": digest(host),
        "package_sha256": package_digest, "adapter": ready, "frames": frames,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profile-gpu-stages", action="store_true")
    parser.add_argument("ticks", nargs="+", type=frame_request)
    args = parser.parse_args()
    capture(args.host, args.package, args.out, args.ticks, profile_gpu_stages=args.profile_gpu_stages)
