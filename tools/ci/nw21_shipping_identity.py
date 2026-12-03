"""PR #70 qualification against the exact DXIL used in the published RTX probe."""
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import nwp_package as nwp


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
NWP_CONTROLS={
    "1080p":"e7b505ad53a5495c2655465950c0c2921ed308cded48302771418988234e23ec",
    "1440p":"41c339c997307384cff2401255941dbbaa8348f76f456f869cc3ba5e06edbbba",
}
BASE_UNAFFECTED="d9fa21f906608e72837a7c28228a589b13d5758095c703269156b3fe911e3e52"
BASE_SCORE="edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d"


def digest(data):
    return sha256(data).hexdigest()


def verify(build):
    for profile,expected in NWP_CONTROLS.items():
        raw=(build/f"cube-assets-{profile}/the_cube.nwp").read_bytes()
        if digest(raw)!=expected:
            raise ValueError(f"{profile}: baseline production NWP differs")
    model=nwp.decode_package((build/"cube-assets-2160p/the_cube.nwp").read_bytes())
    original_blobs=[]; promoted={}
    for s in model.shaders:
        d=digest(s.blob)
        if s.shader_id in MEASURED:
            if s.entry_point!="CSMain" or d!=MEASURED[s.shader_id]:
                raise ValueError(f"2160p: shader {s.shader_id} differs from measured near-first")
            promoted[s.shader_id]=d
        else:
            original_blobs.append([s.shader_id,s.entry_point,d])
    if (promoted!=MEASURED or len(original_blobs)!=224 or
        digest(nwp.canonical_json_bytes(original_blobs))!=BASE_UNAFFECTED or
        digest(model.audio_song)!=BASE_SCORE):
        raise ValueError("2160p: score, unaffected shaders or measured shader IDs differ")
    return {"reference_artifact":15744829301,"measured_primary_dxil":promoted,
            "unaffected_shader_count":224,"unaffected_sha256":BASE_UNAFFECTED,
            "unchanged_package_controls":NWP_CONTROLS,"score_sha256":BASE_SCORE}
