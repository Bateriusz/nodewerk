"""Exact 3840x2160 shipping pin from the physically qualified whole-film modes."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

from nwp_package import canonical_json_bytes

# Native CI artifact 15874108287, checkout cd615383, mode whole-7.
# The original and replacement Windows containers were independently read
# from that artifact and matched the successful physical run's slot receipt.
REFERENCE_HEAD = "95498289495d2ce316c89b8a9ed59e1d73c264a3"
REFERENCE_ARTIFACT = 15874108287
REFERENCE_DXC = "1.8.2407.7"
BASELINE_NWP = "788da6324579b1a2b2302035d207c83425f4bb6e06fa99bab7d0352464d15417"
PROMOTED_NWP = "1e1fdbe0009598ae8341bd7f0331f505a56578ca3eb4b5a78db186965f55ec46"
UNCHANGED_PROJECTION = "e84b3f2e7c7a4fab4764d69c1c529674e46b18117d5a272bef141161f23e8820"
ORIGINAL_SOURCE = "b389a81a89014e4abd4259512a09052f0d1e97c4c9628ab37f888bd19cc04592"
PROMOTED_SOURCE = "c086920732e051c0ba851e13b2de37b491e68418ee34f427415af86ac5c08730"
FRAME_SHA = "a2c1dd0053ea42cc93be2533d7d3fec15aa563a6b14230159cb33da019c3ace3"
RESOURCE_SHA = "bb0656a8d7d046e000d5bbf6baae389d62f5e6c933dd98d37a6c4e6a4e60f878"
SCENE_SHA = "b7b2227974de7f61faa1495a1a69025322df2745484cb19d28cc387ca62c69df"

# Shader slot: entry point and exact tested replacement DXIL.
QUALIFIED = {
    19: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    33: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    47: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    61: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    84: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    85: ("FilmSurfaceDofDepth", "b62c4b44d95f77651d05ccf9152481b10624c690fd2cb99f897eb06b092ea352"),
    96: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    106: ("FilmSurfaceDofDepth", "8ad1df55ba99055aaf010489917d449d3857da7dc32377ca8cfec0365afe491a"),
    117: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    128: ("FilmPrepare", "0bd6b628cec466984e90e36fc941fb1848d480ff2eb26e0dffd0f20bd5fb4d6f"),
    131: ("FilmSurfaceAOFilter", "5f0f8b26f25618f6276103810568934d8065c0555ccf4f7e8ebc176a9c8a925d"),
    141: ("FilmSurfaceDofDepth", "11d593b1861fa16bb96d97738bd63913c8867de505829db738635126ac7f6fd6"),
    152: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    153: ("FilmSurfaceDofDepth", "b1a77b95e36a1b62f8811d14704371e3494b5517b31d5f48705686c314675af3"),
    173: ("FilmSurfaceAOFilter", "3552ccc03ab78c6f7e47b461fb09d3d1432802d6e12c08c88058d57e176da878"),
    187: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
    204: ("FilmSurfaceAOFilter", "8aa62d80623d60ff99eaa1ce90aff1906a84f672a6ea3fbef33bb0530dcc377c"),
}
PARTITION_DEPTH = (85, 106, 153)
SIGNED_HEIGHT = (128, 141)
AO_HALO = (19, 33, 47, 61, 84, 96, 117, 131, 152, 173, 187, 204)


def digest(data):
    return sha256(data).hexdigest()


def _sha(value):
    return digest(canonical_json_bytes(value))


def _source(fingerprint, keys=None):
    # Source qualification does not depend on the host's DXC version.
    # The compiled release still has to match the full Windows package below.
    reference = {**fingerprint, "dxil": REFERENCE_DXC}
    if keys is not None:
        reference["shaders"] = keys
    return _sha(reference)


def specialize(generated, fingerprint, frame, resources, parameters):
    """Replace only the pinned entries, never apply to an edited composition."""
    if (_source(fingerprint) != ORIGINAL_SOURCE
            or _sha([(o.opcode, [v.value for v in o.operands]) for o in frame]) != FRAME_SHA
            or _sha([(r.resource_id, r.size_bytes) for r in resources]) != RESOURCE_SHA
            or _sha([(p.parameter_id, digest(p.value)) for p in parameters if p.type == "film_scene_v1"]) != SCENE_SHA):
        return generated, False
    if (len(generated) != 228 or set(QUALIFIED) != set(PARTITION_DEPTH + SIGNED_HEIGHT + AO_HALO)
            or any(generated[i - 1].entry_point != name for i, (name, _) in QUALIFIED.items())):
        raise ValueError("canonical UHD qualification points at a different shader entry")

    from nw21_partition import stack_tail_source
    from nw21_whole_uhd_batch import break_sources, shader_halo

    result = list(generated)
    signed = dict(zip(SIGNED_HEIGHT, break_sources(*(generated[i - 1].hlsl for i in SIGNED_HEIGHT)), strict=True))
    for i in PARTITION_DEPTH:
        result[i - 1] = replace(generated[i - 1], hlsl=stack_tail_source(generated[i - 1].hlsl))
    for i, source in signed.items():
        result[i - 1] = replace(generated[i - 1], hlsl=source)
    for i in AO_HALO:
        result[i - 1] = replace(generated[i - 1], hlsl=shader_halo(generated[i - 1].hlsl))
    if _source(fingerprint, [(s.hlsl_sha256, s.entry_point, s.target) for s in result]) != PROMOTED_SOURCE:
        raise ValueError("canonical UHD shader source differs from the exact measured whole-film mode")
    return result, True


def verify_compiled(package):
    """Verify the measured 17 slots and expected entries in decoded bytes."""
    found = {s.shader_id: (s.entry_point, digest(s.blob)) for s in package.shaders if s.shader_id in QUALIFIED}
    if len(package.shaders) != 228 or found != QUALIFIED:
        raise ValueError("2160p linked player lacks the exact 17 whole-film RTX-qualified DXILs")
    return {i: sha for i, (_, sha) in found.items()}
