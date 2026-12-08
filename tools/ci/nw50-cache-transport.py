"""Deterministic, non-executable synthetic cache transport probe for NW-50.

No third-party payloads, installed tools, SDK, credentials or build outputs.
The verifier derives the expected bytes from this versioned source, not a
manifest restored from the cache. This is a transport measurement only.
"""
import argparse
import hashlib
import pathlib
import time

BLOCK = 8 * 1024 * 1024
COUNT = 64
SIZE = BLOCK * COUNT
NAME = "synthetic.bin"


def expected_block(index):
    return hashlib.shake_256(
        b"nodewerk/nw50/synthetic-transport/v1/" + index.to_bytes(4, "big")
    ).digest(BLOCK)


def verify(root):
    path = root / NAME
    if not path.is_file() or path.is_symlink() or path.stat().st_size != SIZE:
        raise ValueError("synthetic cache file absent or wrong size")
    if set(root.iterdir()) != {path}:
        raise ValueError("unexpected files in synthetic cache")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for index in range(COUNT):
            actual = stream.read(BLOCK)
            if actual != expected_block(index):
                raise ValueError(f"synthetic cache mismatch at block {index}")
            digest.update(actual)
        if stream.read(1):
            raise ValueError("unexpected trailing data")
    return digest.hexdigest()


def generate(root):
    root.mkdir(parents=True, exist_ok=False)
    with (root / NAME).open("xb") as stream:
        for index in range(COUNT):
            stream.write(expected_block(index))


def negative_controls(root):
    # This directory is separate from the cache and never saved.
    import tempfile
    with tempfile.TemporaryDirectory(prefix="nw50-negative-") as directory:
        candidate = pathlib.Path(directory)
        for label in ("missing", "truncated"):
            if label == "truncated":
                (candidate / NAME).write_bytes(b"not the complete payload")
            try:
                verify(candidate)
            except ValueError:
                print(f"NW50 negative_{label}=rejected")
            else:
                raise RuntimeError(f"negative control accepted: {label}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("generate", "verify"))
    parser.add_argument("root", type=pathlib.Path)
    args = parser.parse_args()
    start = time.perf_counter()
    if args.mode == "generate":
        generate(args.root)
    digest = verify(args.root)
    negative_controls(args.root)
    print(f"NW50 synthetic_bytes={SIZE} sha256={digest} {args.mode}_verify_seconds={time.perf_counter()-start:.3f}")


if __name__ == "__main__":
    main()
