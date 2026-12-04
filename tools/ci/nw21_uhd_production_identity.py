"""Verify the standard three linked Cube players before production upload."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

import cube_delivery as cube
from nw21_shipping_identity import BASE_SCORE, NWP_CONTROLS, unchanged_projection
import nw21_whole_uhd_promotion as whole_rtx

# These are DIAGNOSTICS 15 production candidates, not optional runtime probes.
# The verified D15 shipping-package baseline is from archive 15836321894.
BASELINE_HEAD = "62e1b9e7d915bb216b54a5f587845b7b2b5496e3"
BASELINE_NWP = "cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af"
BASELINE_PROJECTION = "3a9b8f478905cbfab2dbff3ba87482940626e7401eab245823ceeb8a5a89cb0b"
REFERENCE_ARTIFACT = 15836321894
MEASURED = {
    71: "e8619b65d320920ed46faa6debfb3c97e429611567bfe07a51c7456b940a58bb",
    92: "7061d015e8ed3a0f119fa5491eb607e8199b4a806fcef316fcc71b22181e03a0",
    148: "9b83afc7078a75c297145922677131476b8835f4ba6b65f9d72d64e5c6653938",
    169: "443d7688cd415997c1d5ac3395ac303ea2da598627d7999477b99bd782e47709",
}
# The final combined package intentionally changes each atlas. These
# projections were calculated from the exact pre-caption Windows controls;
# the full final atlases below independently pin every original overlay byte
# and the one approved new caption, at each native extent.
PRE_CAPTION_WITHOUT_ATLAS = {
    "1080p": "117811239d95e4824e7923ea09c9c2708e092ffd6e7f395a8de59e351889de0f",
    "1440p": "d3492f51870b9dff792c391c07573ce72adcea0f5c2896441caf1270d9c7a4bd",
    "2160p": "1994253cc81d8323442c3b7d08e3f6802e2a6c771ea1a2a48d147bdb330ca453",
}
CAPTION_ATLAS = {
    "1080p": "486f1acfb695d424483e02ab9262b19af3b8c25aeaa9f7451b312007f3968915",
    "1440p": "68f529f282fd4fa26e17ed14d5d1d7bcabccfab26f8508eb67c114a873e5d202",
    "2160p": "4f77d4ec79b726484522c0214eb1d21915e95e14030e56a77c183e90e57146a0",
}
# Once captioned the two smaller production packages are now full byte pins.
CAPTIONED_CONTROLS = {
    "1080p": "43d943d14dea0fdaa4d6091b309e4d80623125b3dc4ea7658837f0e6b471d087",
    "1440p": "4c78808bc8852ccd1239ce343977814d457bdd0251b2bc0901d0edf9dac0bfde",
}


def digest(data):
    return sha256(data).hexdigest()


def qualified_uhd(package):
    found = {s.shader_id: digest(s.blob) for s in package.shaders
             if s.shader_id in MEASURED and s.entry_point == "CSMain"}
    if len(package.shaders) != 228 or found != MEASURED:
        raise ValueError("2160p linked player lacks the exact four RTX-qualified DXILs")
    return found


def exact_score(package):
    if package.audio_song is None or digest(package.audio_song) != BASE_SCORE:
        raise ValueError("linked player differs from the accepted B score")


def verify_uhd(raw):
    """Exact uncaptioned control check against the qualified shader baseline."""
    package = cube.nwp_package.decode_package(raw)
    found = qualified_uhd(package)
    exact_score(package)
    # The exact ordinary baseline projection drops only these four payload
    # sizes/digests and the two mechanically derived fingerprints. All other
    # shader bytes, resources, init/dispatch/Present schedule, and cue data
    # are still bound, including the existing c_break and pre-c/f caches.
    if unchanged_projection(package, MEASURED) != BASELINE_PROJECTION:
        raise ValueError("2160p linked player differs from the tested baseline outside four shaders")
    return found


def without_atlas(package, promoted_slots):
    obj = package.to_dict()
    for name in ("compiler_fingerprint", "profile_fingerprint"):
        del obj["capability"][name]
    for shader in obj["shaders"]:
        if shader["shader_id"] in promoted_slots:
            del shader["blob_sha256"]
            del shader["blob_size"]
    resource, = (r for r in obj["resources"] if r["resource_id"] == 8)
    parameter, = (p for p in obj["parameters"] if p["parameter_id"] == 8)
    del resource["size_bytes"]
    for name in ("component_count", "value_sha256", "value_bytes"):
        del parameter[name]
    return digest(cube.nwp_package.canonical_json_bytes(obj))


def verify_captioned(profile, raw):
    package = cube.nwp_package.decode_package(raw)
    atlas, = (p.value for p in package.parameters
              if p.parameter_id == 8 and p.name == "nw.buffer.init.8" and p.type == "film_overlay_v1")
    if digest(atlas) != CAPTION_ATLAS[profile]:
        raise ValueError(f"{profile}: the linked atlas does not contain the exact approved titles")
    exact_score(package)
    if profile == "2160p":
        earlier = qualified_uhd(package)
        promoted = whole_rtx.verify_compiled(package)
        if unchanged_projection(package, whole_rtx.QUALIFIED) != whole_rtx.UNCHANGED_PROJECTION:
            raise ValueError("2160p linked player changed outside the 17 whole-film shader payloads")
        if digest(raw) != whole_rtx.PROMOTED_NWP:
            raise ValueError("2160p linked player differs from the exact promoted Windows package")
        return {**earlier, **promoted}
    if without_atlas(package, {}) != PRE_CAPTION_WITHOUT_ATLAS[profile]:
        raise ValueError(f"{profile}: linked player differs outside the exact title and shader scope")
    return {}


def verify(build, revision, *, pre_caption=False):
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("invalid CI checkout identity")
    profiles = {}
    for profile, extent in cube.CUBE_EXTENTS.items():
        directory = build / f"cube-delivery-{profile}"
        name = cube.PLAYER if profile == "1080p" else f"the-cube-{profile}.exe"
        image = cube._load(directory / name, cube.IMAGE_MAX)
        raw = cube.embedded_package(image)
        exported = cube._load(build / f"cube-assets-{profile}" / cube.PACKAGE,
                              cube.nwp_package.MAX_PACKAGE_BYTES)
        record = json.loads(cube._load(directory / cube.RECEIPT, 64 * 1024))
        exe_sha, package_sha = digest(image), digest(raw)
        if raw != exported or any(record.get(key) != expected for key, expected in {
            "revision": revision, "render_profile": profile, "render_extent": list(extent),
            "score_sha256": BASE_SCORE, "executable_sha256": exe_sha,
            "package_sha256": package_sha, "executable_bytes": len(image), "package_bytes": len(raw),
        }.items()):
            raise ValueError(f"{profile}: the linked player does not match the ordinary package or receipt")
        if pre_caption:
            if profile == "2160p":
                promoted = verify_uhd(raw)
            elif package_sha != NWP_CONTROLS[profile]:
                raise ValueError(f"{profile}: the linked control package is not byte-identical")
        else:
            changes = verify_captioned(profile, raw)
            if profile == "2160p":
                promoted = changes
            elif package_sha != CAPTIONED_CONTROLS[profile]:
                raise ValueError(f"{profile}: the linked captioned control package is not byte-identical")
        profiles[profile] = {"render_extent": list(extent), "file": name,
                             "package_sha256": package_sha, "executable_sha256": exe_sha}

    return {"revision": revision,
            "baseline_reference_head": BASELINE_HEAD if pre_caption else whole_rtx.REFERENCE_HEAD,
            "baseline_package_sha256": BASELINE_NWP if pre_caption else whole_rtx.BASELINE_NWP,
            "reference_artifact": REFERENCE_ARTIFACT if pre_caption else whole_rtx.REFERENCE_ARTIFACT,
            "pre_caption_uhd_projection_sha256": BASELINE_PROJECTION,
            "caption_normalized_package_projection_sha256": None if pre_caption else
                {p: PRE_CAPTION_WITHOUT_ATLAS[p] for p in CAPTIONED_CONTROLS},
            "whole_uhd_unchanged_projection_sha256": None if pre_caption else whole_rtx.UNCHANGED_PROJECTION,
            "unchanged_shader_count": 224 if pre_caption else 211,
            "promoted_uhd_dxil_sha256": promoted, "score_sha256": BASE_SCORE, "profiles": profiles,
            "title_atlas_sha256": None if pre_caption else CAPTION_ATLAS,
            "pre_caption_control_sha256": NWP_CONTROLS,
            "captioned_control_sha256": None if pre_caption else CAPTIONED_CONTROLS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    print("NW21_UHD_PRODUCTION_IDENTITY=" + json.dumps(verify(args.build, args.revision), sort_keys=True))


if __name__ == "__main__":
    main()
