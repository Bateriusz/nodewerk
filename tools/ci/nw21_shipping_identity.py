"""PR #70 qualification against the exact DXIL used in the published RTX probe."""
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import nwp_package as nwp
import nw21_break_cache as cache


# SHA256 extracted from the verified artifact 15744829301 (CI 47139291175,
# PR a8ea0d1625e19adc2680b25a8d738b182c3f2d1d). The four new blobs are the
# "near-first" arm, not the trace-witness arm. QHD uses its normal corrected
# production NWP, not the legacy rounded diagnostic baseline.
MEASURED={
    71:"d4374e2569e42cbb7e7207f5a1b16321b1c8bce836195ca8f4fafc78a9be29d0",
    92:"9d9f3a30e56fb99150948a47090509904e7147a52c02b142c98dff5eb9cf1c0e",
    148:"945e0129bcb745ff2741928edca6198b24fdd3809114dd05e3d2b980b5064223",
    169:"91ae516a0ce67441837192810fd970711f6cf704a8194d3957da7b4c94b32264",
}
# These two DXIL blobs are from the physically measured R2 cache arm of
# artifact 15762534953, not from its otherwise identical ordinary UHD NWP.
BREAK_MEASURED={
    127:"4d28e20e4da9ddbdea51d041889a1abb5512d5e4d9b678ab4f11f076c014b3f0",
    128:"de31e3dc13bdd9159afe40417af117c4e1741e3f9a6d915d8e5b4e80fc576e60",
}
NWP_CONTROLS={
    "1080p":"e7b505ad53a5495c2655465950c0c2921ed308cded48302771418988234e23ec",
    "1440p":"41c339c997307384cff2401255941dbbaa8348f76f456f869cc3ba5e06edbbba",
}
BASE_UNAFFECTED="0b52fe41bec54e187bf413fe504ba51f8eb21ab02bf50d6b3b93744660dac11a"
# Canonical projection of the verified R2 ordinary UHD package 0e89d91b… .
# Exclude exactly the two newly promoted blobs and the two derived identities.
BASE_PROJECTION="1772623834126ee6f6c2473fc237290ea119b8b7025d6fb64206b1d03ff19be5"
BASE_SCORE="edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d"


def digest(data):
    return sha256(data).hexdigest()


def verify(build):
    for profile,expected in NWP_CONTROLS.items():
        raw=(build/f"cube-assets-{profile}/the_cube.nwp").read_bytes()
        if digest(raw)!=expected:
            raise ValueError(f"{profile}: baseline production NWP differs")
    model=nwp.decode_package((build/"cube-assets-2160p/the_cube.nwp").read_bytes())
    original_blobs=[]; promoted={}; cache_blobs={}
    for s in model.shaders:
        d=digest(s.blob)
        if s.shader_id in MEASURED:
            if s.entry_point!="CSMain" or d!=MEASURED[s.shader_id]:
                raise ValueError(f"2160p: shader {s.shader_id} differs from measured near-first")
            promoted[s.shader_id]=d
        elif s.shader_id in BREAK_MEASURED:
            if s.entry_point!={127:"CSMain",128:"FilmPrepare"}[s.shader_id] or d!=BREAK_MEASURED[s.shader_id]:
                raise ValueError(f"2160p: shader {s.shader_id} differs from the measured R2 cache arm")
            cache_blobs[s.shader_id]=d
        else:
            original_blobs.append([s.shader_id,s.entry_point,d])
    if (promoted!=MEASURED or cache_blobs!=BREAK_MEASURED or len(original_blobs)!=222 or
        digest(nwp.canonical_json_bytes(original_blobs))!=BASE_UNAFFECTED or
        digest(model.audio_song)!=BASE_SCORE or unchanged_projection(model)!=BASE_PROJECTION):
        raise ValueError("2160p: unaffected package declarations, schedules, score or shader blobs differ")
    _,_,data,scratch,_,frame=cache.program()
    addr=cache.check_schedule(model,data,scratch,frame)
    return {"reference_artifact":15762534953,"near_first_reference_artifact":15744829301,
            "measured_primary_dxil":promoted,"measured_break_dxil":cache_blobs,
            "unaffected_shader_count":226,"unchanged_package_projection_sha256":BASE_PROJECTION,
            "unchanged_package_controls":NWP_CONTROLS,"score_sha256":BASE_SCORE,
            "break_cache_scratch_byte_range":[addr,addr+cache.HEIGHT_BYTES],
            "added_dispatches":0,"added_barriers":0}


def unchanged_projection(model):
    obj=model.to_dict()
    for name in ("compiler_fingerprint","profile_fingerprint"):
        del obj["capability"][name]
    for shader in obj["shaders"]:
        if shader["shader_id"] in BREAK_MEASURED:
            del shader["blob_sha256"]
            del shader["blob_size"]
    return digest(nwp.canonical_json_bytes(obj))
