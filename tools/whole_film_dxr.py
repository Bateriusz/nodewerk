"""Opt-in Common-bound DXR comparison for the stock standalone film target.

The normal film NWP is not changed. The NWD2 decoder and hardware dispatch
receipt are shared with the independently qualified inline-ray runtime.
"""
from __future__ import annotations

from pathlib import Path
import tempfile

import film_pe
import nw23_dxr as dxr
import nw23_warp_fixture as warp

SIDE = "film-dxr.bin"
SCHEMA = "nodewerk.film.inline-dxr.v1"


def resource_script(directory):
    base = Path(directory).resolve()
    if any(c in base.as_posix() for c in '"\r\n'):
        raise ValueError("invalid film resource directory")
    rows = (("100 RCDATA", "film.nwp"), (f"{dxr.PE_ID} {dxr.PE_TYPE}", SIDE),
            (f"{warp.RESOURCE_ID} {warp.RESOURCE_TYPE}", warp.NAME))
    return "#pragma code_page(65001)\n" + "".join(
        f'{key} "{(base / name).as_posix()}"\n' for key, name in rows)


def prepare(graph, directory, report, dxc, optimization, *, dev=False):
    """Populate only the private linker stage, using the freshly exported Common bytes."""
    directory = Path(directory)
    raw = (directory / "film.nwp").read_bytes()
    model = dxr.nwp.decode_package(raw, allow_dev=dev)
    document, film = dxr.graph(Path(graph))
    extent = tuple(report["render_extent"])
    dxr.require(report["package_file"] == "film.nwp" and report["package_sha256"] == dxr.digest(raw)
                and dxr.whole.RENDER_PROFILES.get(report["render_profile"]) == extent
                and report["score_sha256"] == dxr.digest(film.score), "film export identity mismatch")
    sources, cases = dxr.ordinary_sources(document, film, model, extent, generic=True, optimization=optimization)
    version = dxr.compiler.query_dxc_version(str(dxc))
    pin = dxr.compiler.load_pinned_dxc_version(dxr.ROOT)
    dxr.require(version == model.capability.toolchain_dxc_version and (dev or pin in version),
                "DXR compiler differs from the Common export")
    with tempfile.TemporaryDirectory(prefix=".ray-", dir=directory) as tmp:
        side = dxr.compile_bound_sidecar(raw, cases, sources, Path(tmp), dxc, pin, dev, optimization)
    _, slots = dxr.inspect_sidecar(side, raw)
    fixture, info = warp.build(dxc, version, dev=dev)
    (directory / SIDE).write_bytes(side)
    (directory / warp.NAME).write_bytes(fixture)
    (directory / "nw23_warp_fixture_info.h").write_text(
        '#pragma once\n'
        f'inline constexpr char kNw23WarpSmokePackageSha256[]="{info["package_sha256"]}";\n'
        f'inline constexpr std::size_t kNw23WarpSmokePackageBytes={len(fixture)}u;\n',
        encoding="ascii", newline="\n")
    (directory / "film_dxr_identity.h").write_text(
        f'#pragma once\ninline constexpr char kFilmDxrSideSha256[]="{dxr.digest(side)}";\n',
        encoding="ascii", newline="\n")
    (directory / "film_assets.rc").write_text(resource_script(directory), encoding="utf-8", newline="\n")
    return dict(schema=SCHEMA, default_backend="common", hardware="not_run",
                common_sha256=dxr.digest(raw), score_sha256=dxr.digest(film.score),
                sidecar_sha256=dxr.digest(side), warp=info, shader_slots=slots,
                cues=[dict(index=c["index"], begin=c["begin"], end=c["end"], route=c["ray_route"],
                           slots=c["ray_slots"]) for c in cases])


def verify_image(image, common, info):
    side = film_pe.embedded_resource(image, dxr.PE_TYPE, dxr.PE_ID, dxr.SIDE_MAX)
    fixture = film_pe.embedded_resource(image, warp.RESOURCE_TYPE, warp.RESOURCE_ID, warp.MAX_BYTES)
    if (film_pe.embedded_package(image) != common or info["schema"] != SCHEMA
            or info["common_sha256"] != dxr.digest(common) or info["sidecar_sha256"] != dxr.digest(side)):
        raise ValueError("linked film DXR resource identity mismatch")
    model = dxr.nwp.decode_package(common)
    cues, slots = dxr.inspect_sidecar(side, common)
    if (info["shader_slots"] != slots or info["score_sha256"] != dxr.digest(model.audio_song)
            or info["warp"] != warp.inspect(fixture, model.capability.toolchain_dxc_version)):
        raise ValueError("linked film DXR shader/score/smoke identity mismatch")
    records = info["cues"]
    if len(cues) != len(records) or any(
            row["index"] != i or (row["begin"], row["end"]) != cue[:2]
            or row["slots"] != [slot["id"] for slot in slots if slot["cue"] == i]
            for i, (row, cue) in enumerate(zip(records, cues, strict=True))):
        raise ValueError("linked film DXR coverage mismatch")
    return (f'NW23_DXR_ASSETS=verified hardware:not_run package_sha256:{dxr.digest(common)} '
            f'sidecar_sha256:{dxr.digest(side)} cues:{len(cues)} shaders:{len(slots)}')


def verify_native(exe, image, common, info):
    marker = verify_image(image, common, info)
    lines = dxr.linked_probe(exe, "--verify-dxr-assets", 60).stdout.splitlines()
    markers = (marker, dxr.ROOT_SERIALIZER, dxr.native_asset_record(info["warp"]))
    routes = [f'NW23_CUE_ROUTE=cue:{row["index"]} route:{row["route"]}' for row in info["cues"]]
    if (any(lines.count(m) != 1 for m in markers) or
            [s for s in lines if s.startswith("NW23_CUE_ROUTE=")] != routes):
        raise ValueError("native film DXR verification disagrees with bound resources or cue routes")
