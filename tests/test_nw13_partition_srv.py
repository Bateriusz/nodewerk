"""The production split tree is an immutable SRV, not a DXIL literal array."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

import film_heightfield as maps
import film_partition as partition
import film_scene_table as table
from test_nw13_scalar_map_srv import _scene, _core_end


def test_partition_cues_preserve_exact_source_records_and_map_abi():
    # c_pre_d has only partition data. The others also exercise map+partition.
    for cue in ("c_pre_d","c_pre_e","c_post_aa","c_post_ab"):
        blob,source,scene=_scene(cue)
        assert blob[4:8]==(3).to_bytes(4,"little") and table.validate(blob)
        raw=json.loads((ROOT/"productions/nw20"/(cue+".production.json")).read_bytes())
        part=raw["analytic_surfaces"]["partition"]
        start=maps.scalar_map_end(blob,_core_end(blob),allow_empty=True)
        assert start is not None
        tag,count,depth,*half=partition.TABLE_HEADER.unpack_from(blob,start)
        assert tag==partition.TABLE_MAGIC and count==part["plane_count"]
        assert depth==scene.film_surfaces["partition"].stack and half==part["half"]
        assert blob[start+partition.TABLE_HEADER.size:]==base64.b64decode(part["planes_le"],validate=True)
        assert "partitionRecordWords" in source and "sceneWords[record+5u]" in source
        assert "partitionPlanes[" not in source and "partitionChildren[" not in source
        actual_maps=maps.scalar_maps(scene.film_surfaces)
        assert (start == _core_end(blob)+maps.SCALAR_MAP_DIRECTORY.size)==(not any(actual_maps))
        if any(actual_maps):
            assert "if(word(4)!=3u)" in source
    for cue,version in (("c_pre_b",1),("c_pre_c",2)):
        blob,source,_=_scene(cue)
        assert blob[4]==version and table.validate(blob)
        assert "partitionRecordWords" not in source
        if version==2:
            assert "if(word(4)!=2u)" in source


def test_partition_malformed_wire_rejected_by_both_readers(tmp_path):
    blob,_,_=_scene("c_pre_d")
    start=maps.scalar_map_end(blob,_core_end(blob),allow_empty=True)
    records=start+partition.TABLE_HEADER.size

    def change(at,fmt,n):
        return blob[:at]+struct.pack(fmt,n)+blob[at+struct.calcsize(fmt):]

    invalid={
        "truncated":blob[:-1],
        "extra":blob+b"\0",
        "foreign-tag":change(start,"<I",0),
        "zero-count":change(start+4,"<I",0),
        "oversized-count":change(start+4,"<I",0xffffffff),
        "zero-depth":change(start+8,"<I",0),
        "overstated-depth":change(start+8,"<I",partition.MAX_STACK),
        "infinite-half":change(start+12,"<d",float("inf")),
        "nan-normal":change(records,"<f",float("nan")),
        "overlong-offset":change(records+12,"<f",1e6),
        "backward-child":change(records+16,"<i",0),
        "too-large-child":change(records+16,"<i",999999),
        "duplicate-child":change(records+20,"<i",struct.unpack_from("<i",blob,records+16)[0]),
        "with-no-root-edge":blob[:records+16]+struct.pack("<ii",-1,-1)+blob[records+24:],
        "downgrade-keeps-tail":change(4,"<I",2),
    }
    assert all(not table.validate(value) for value in invalid.values())
    cpp=shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if not cpp:
        pytest.skip("portable C++ compiler unavailable")
    source=tmp_path/"readers.cpp"
    source.write_text(r'''
#include "package/film_scene_wire.h"
#include "player/dlss_camera.h"
#include <cstdint>
#include <fstream>
#include <iterator>
#include <vector>
int main(int argc, char** argv) {
    for (int i=1;i<argc;++i) {
        std::ifstream input(argv[i], std::ios::binary);
        std::vector<std::uint8_t> v(std::istreambuf_iterator<char>{input}, {});
        if (nw::package::filmwire::Valid(v) != (i == 1)) return i;
        if (i == 1 && !nw::player::dlss_camera_detail::View(v).valid) return 80;
    }
}
''',encoding="utf-8",newline="\n")
    executable=tmp_path/"readers"
    subprocess.run([cpp,"-std=c++20","-Wall","-Wextra","-Werror","-I",str(ROOT/"src"),
                    str(source),"-o",str(executable)],check=True)
    cases=[tmp_path/"correct.bin",*(tmp_path/(name+".bin") for name in invalid)]
    for path,data in zip(cases,[blob,*invalid.values()],strict=True):
        path.write_bytes(data)
    subprocess.run([str(executable),*map(str,cases)],check=True)
