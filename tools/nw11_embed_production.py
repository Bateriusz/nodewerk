#!/usr/bin/env python3
"""Bind NW-11 measurement executables to the byte-verified NW-07 package."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import nw05_export
import nw11_contract as contract
from canonical_export_reproducibility import FILES, verified_arm
import nw11_production_binding as binding

VARIANTS = {
    "nw11_common_baseline": "common",
    "nw11_fallback_common": "common",
    "nw11_common_analytic": "analytic",
    "nw11_fallback_analytic": "analytic",
    "nw11_optional_mesh": "mesh",
    "nw11_optional_ray": "ray",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def embed(proof_dir: Path, executable_dir: Path, commit: str, *, variants=tuple(VARIANTS),
          allow_complete_distribution_over_proof_tier: bool = False) -> None:
    proof = json.loads((proof_dir / "common-regression.json").read_text(encoding="utf-8"))
    binding.verify_proof(proof, commit)
    if proof.get("format") != "canonical-export-reproducibility.v2":
        raise ValueError("current production requires a same-revision reproducibility proof")
    candidate, _ = verified_arm(proof_dir, commit, allow_complete_distribution_over_proof_tier=allow_complete_distribution_over_proof_tier)
    shutil.copyfile(candidate / FILES[0], executable_dir / "nw11-canonical-release.exe")
    package = (candidate / FILES[1]).read_bytes()
    graph = json.loads((candidate / "export-report.json").read_bytes())["graph"]
    loop = {"graph_sha256": graph["graph_sha256"], "loop_boundary": graph["loop_boundary"]}
    (executable_dir / "nw11-canonical-loop.json").write_bytes(contract.canonical_json_bytes(loop))
    manifest = (candidate / FILES[2]).read_bytes()
    link = json.loads(manifest)
    package_hash, manifest_hash = binding.verify_proof(proof, commit)
    payloads = binding.read_payloads(executable_dir / "compiled-specializations")
    bindings = []
    for name in variants:
        specialization = VARIANTS[name]
        path = executable_dir / (name + ".exe")
        template = path.read_bytes()
        specialized, displaced = binding.specialize_package(package, specialization)
        overlay = {
            "format": "nw11-production-specialization.v1",
            "tested_commit": commit,
            "specialization": specialization,
            "canonical_package_sha256": sha(package),
            "specialized_package_sha256": sha(specialized),
            "displaced_canonical_shaders": displaced,
            "canonical_link_manifest_sha256": sha(manifest),
            "template_sha256": sha(template),
            "link_metadata": link["link_metadata"],
        }
        payload = json.dumps(overlay, sort_keys=True, separators=(",", ":")).encode()
        image = nw05_export.embed_package(template, specialized, payload)
        if nw05_export.extract_embedded_package(image) != (specialized, payload):
            raise ValueError("embedded image round trip failed")
        path.write_bytes(image)
        record = binding.inspect(image, commit=commit, specialization=specialization,
                                 package_sha256=package_hash, manifest_sha256=manifest_hash,
                                 payloads=payloads, canonical_package=package)
        bindings.append({"file": path.name, **record})
    (executable_dir / "nw11-common-regression.json").write_bytes(
        (proof_dir / "common-regression.json").read_bytes())
    (executable_dir / "nw11-production-binding.json").write_text(
        json.dumps({"commit": commit, "artifacts": bindings}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proof", type=Path, required=True)
    parser.add_argument("--executables", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--allow-over-256-kib", action="store_true")
    parser.add_argument("--variant", action="append", choices=VARIANTS,
                        help="Bind only these named variants; defaults to all canonical variants.")
    args = parser.parse_args()
    embed(args.proof, args.executables, args.commit,
          variants=tuple(dict.fromkeys(args.variant or VARIANTS)),
          allow_complete_distribution_over_proof_tier=args.allow_over_256_kib)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
