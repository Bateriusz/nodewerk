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
# Embedded replacement containers extracted from probe artifact 15775594098
# at b8a4f90; the Windows link receipt reports the same four cache hashes.
PRE_HEIGHT_MEASURED={
    57:"52a6f92a20ffe9159b2f52380ad54990df2dda8237eb6babf5aecac15fc4c862",
    58:"1196aae43145da6ca2ee3f624451d34830e6fc1d5e2eb44a53ffb6a85b07087c",
    113:"47c69fa306f2e19f310e63ed914f4a2fcd7e22fc80c44ceb09f2d87f0fc137b5",
    114:"f79bbd22ae3851d4b804ec903f1d1cadbcbe4f0193a350a0089d47bc1538a01f",
}
BASE_PLAYED_HEAD="26e3b1e082f6eaaeb0359a5c729214c751dcfd74"
BASE_PLAYED_NWP="31fbbcd6358c46eae18104d9e17651e8900bc5d2dd2e712402529c16f12c639c"
# Canonical projection of artifact 15769004831. Exclude only the four new
# shader blobs and the two derived fingerprints; all 224 other shader
# payloads, including earlier c_break and near-first, are still included.
BASE_PLAYED_PROJECTION="2134166c49711724147331d19f362bcac69a992613cc7424c2b0deb5a673f19a"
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


def verify(build,*,pre_height=True):
    import nw21_pre_height_probe as height
    for profile,expected in NWP_CONTROLS.items():
        raw=(build/f"cube-assets-{profile}/the_cube.nwp").read_bytes()
        if digest(raw)!=expected:
            raise ValueError(f"{profile}: baseline production NWP differs")
    raw=(build/"cube-assets-2160p/the_cube.nwp").read_bytes()
    model=nwp.decode_package(raw)
    original_blobs=[]; promoted={}; cache_blobs={}; pre_height_blobs={}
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
        elif pre_height and s.shader_id in PRE_HEIGHT_MEASURED:
            if (s.entry_point!={57:"CSMain",58:"FilmPrepare",113:"CSMain",114:"FilmPrepare"}[s.shader_id]
                    or d!=PRE_HEIGHT_MEASURED[s.shader_id]):
                raise ValueError(f"2160p: shader {s.shader_id} differs from the measured two-cue cache")
            pre_height_blobs[s.shader_id]=d
        else:
            original_blobs.append([s.shader_id,s.entry_point,d])
    if promoted!=MEASURED or cache_blobs!=BREAK_MEASURED or digest(model.audio_song)!=BASE_SCORE:
        raise ValueError("2160p: unaffected package declarations, schedules, score or shader blobs differ")
    if pre_height:
        if (pre_height_blobs!=PRE_HEIGHT_MEASURED or len(original_blobs)!=218 or
                unchanged_projection(model,PRE_HEIGHT_MEASURED)!=BASE_PLAYED_PROJECTION):
            raise ValueError("2160p: package outside the four measured shader slots differs from played 26e3b1e")
    elif (len(original_blobs)!=222 or digest(raw)!=BASE_PLAYED_NWP or
          digest(nwp.canonical_json_bytes(original_blobs))!=BASE_UNAFFECTED or
          unchanged_projection(model)!=BASE_PROJECTION):
        raise ValueError("2160p: historical probe requires the unchanged 26e3b1e package")
    film,_,data,scratch,_,frame=cache.program()
    addr=cache.check_schedule(model,data,scratch,frame)
    result={"reference_artifact":15762534953,"near_first_reference_artifact":15744829301,
            "measured_primary_dxil":promoted,"measured_break_dxil":cache_blobs,
            "unaffected_shader_count":224 if pre_height else 226,
            "unchanged_package_projection_sha256":BASE_PLAYED_PROJECTION if pre_height else BASE_PROJECTION,
            "unchanged_package_controls":NWP_CONTROLS,"score_sha256":BASE_SCORE,
            "break_cache_scratch_byte_range":[addr,addr+cache.HEIGHT_BYTES],
            "added_dispatches":0,"added_barriers":0}
    if pre_height:
        ranges={}
        for cue in height.CUES:
            data,scratch,_,frame=height.program(film,cue)
            ranges[cue.key]=height.check_schedule(model,cue,data,scratch,frame)
        result.update(
            pre_height_reference_artifact=15775594098,
            previous_ordinary_head=BASE_PLAYED_HEAD,
            previous_ordinary_package_sha256=BASE_PLAYED_NWP,
            measured_pre_height_dxil=pre_height_blobs,
            pre_height_scratch_byte_ranges=ranges,
        )
    return result


def unchanged_projection(model,slots=BREAK_MEASURED):
    obj=model.to_dict()
    for name in ("compiler_fingerprint","profile_fingerprint"):
        del obj["capability"][name]
    for shader in obj["shaders"]:
        if shader["shader_id"] in slots:
            del shader["blob_sha256"]
            del shader["blob_size"]
    return digest(nwp.canonical_json_bytes(obj))
