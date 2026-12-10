#!/usr/bin/env python3
"""Entrypoint of the sealed exact-tree Linux NW12A verifier, never an artifact member."""
from __future__ import annotations

import os
from pathlib import Path
import sys

snapshot = Path(sys.argv[1])
evidence = Path(sys.argv[2])
if (Path(__file__).resolve().parents[2] != snapshot or snapshot.resolve() != snapshot
        or evidence.resolve() != evidence or snapshot.is_relative_to(evidence)
        or evidence.is_relative_to(snapshot)):
    raise SystemExit("invalid immutable NW12A verifier path")
sys.path[:0] = [str(snapshot / "tools"), str(snapshot / "tools/ci")]
from nw12a_verdict import verify_live

verify_live(snapshot, evidence, dict(os.environ))
