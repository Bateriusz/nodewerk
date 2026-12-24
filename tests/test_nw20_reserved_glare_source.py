"""Private source-only Glare reservation controls; no real linking or tool use."""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT=Path(__file__).absolute().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as cc
import nw20_composition as composition
import nw20_whole_film as whole

GLARE="glare_windows"
STOCK=(ROOT/"samples/debris-village-study/debris-village-study.nwgraph").read_text()
COMPILE=dict(dxc=None,cache_dir=None,optimization="O2",allow_unpinned_dxc=False,stage=None)


def key(s, *, native=False):
    return cc.glare_directive_key(s,0,len(s),native_parameters=native)


@pytest.mark.parametrize("line,python,native", [
    ('param glare_windows 0',GLARE,GLARE),
    ('"param" "glare_windows" value',GLARE,GLARE),
    ('"param"glare_windows value',GLARE,None),
    (r'para"m" glare_win"dows" value',None,GLARE),
    (r'param "glare_wi\x6edows" value',None,GLARE),
    (r'param "glare_wi\x6Edows" value',None,GLARE),
    (r'param "glare_wi\x6Zdows" value',None,None),
    ('param\u2003glare_windows v',GLARE,None),
    ('param\r\v\fglare_windows v',GLARE,GLARE),
    ('param glare_windows#comment',GLARE,GLARE),
    ('param glare_windowsX',None,None),
    ('#param glare_windows',None,None),
    ('param text "param glare_windows"',None,None),
    ('param "" glare_windows',None,None),
    ('param "glare_windows',GLARE,None),
    ('param glare_windows "unterminated',GLARE,GLARE),
    ('param "glare" good', 'glare','glare'),
])
def test_actual_dialect_key(line,python,native):
    assert key(line)==python
    assert key(line,native=True)==native


def test_reserved_delay_before_any_stock_line_or_value_allocation():
    text=" "*65536+"param"+"\t"*65536+"glare_windows "+'"'+("x"*262144)
    class Watch(str):
        def __getitem__(self,k):
            if isinstance(k,slice):
                pytest.fail("reserved raw line copied before rejection")
            return super().__getitem__(k)
    with patch.object(cc,"_tokenize_line",side_effect=AssertionError("stock tokenizer copied the row")):
        doc,issues=cc.parse_graph_text(Watch(text),source_name="late-closed-key")
    assert doc is None and len(issues)==1 and "reserved for private" in issues[0]["message"]


def test_native_parameter_scope_vs_legacy_only_unicode():
    # The chosen node is one of the actual native parameter grammar opt-ins.
    base='node light nw.light.directional@4.0.0 frequency=initialization residency=logical\n'
    _,canonical=cc.parse_graph_text(base+r'param "glare_wi\x6edows" ""'+"\n")
    _,unicode=cc.parse_graph_text(base+'param\u2003glare_windows ""\n')
    assert any("reserved for private" in d["message"] for d in canonical)
    assert not any("reserved for private" in d["message"] for d in unicode)


def test_stock_glare_with_huge_whitespace_retains_same_parsed_source_and_role():
    delayed=STOCK.replace("  param glare "," "*65536+"param"+"\t"*65536+"glare ",1)
    first,issues=cc.parse_graph_text(STOCK)
    second,later=cc.parse_graph_text(delayed)
    assert not issues and not later and first is not None and second is not None
    assert first.nodes==second.nodes and first.settings==second.settings
    assert len(delayed)-len(STOCK)>128000


def test_typed_ast_refuses_saved_imported_direct_observer_before_use(tmp_path):
    doc=SimpleNamespace(nodes={"owned":SimpleNamespace(params={GLARE:object()})})
    held_legacy=object()
    with patch.object(whole,"raster_inputs",side_effect=AssertionError("ordinary lowering entered")), \
         patch.object(whole,"reference_delivery",side_effect=AssertionError("export entered")), \
         patch.object(whole,"_require_observer",side_effect=AssertionError("observer tested")), \
         patch.object(composition,"_file",side_effect=AssertionError("peer opened")):
        for loader in (lambda:composition.read(doc),lambda:whole.export(doc,tmp_path/"should-not-exist"),
            *(lambda observer=o:whole.lower_program(doc,held_legacy,b"", (1920,1080),observer=observer)
              for o in (False,True)),
            *(lambda observer=o:whole.compile_whole(doc,held_legacy,b"",observer=observer,**COMPILE)
              for o in (False,True))):
            with pytest.raises(cc.CompilerError, match="reserved for private"):
                loader()
    assert not (tmp_path/"should-not-exist").exists()


def test_actual_portable_native_parser(tmp_path):
    binary=os.environ.get("NODEWERK_GLARE_TEST_NATIVE")
    if not binary:
        pytest.skip("actual private test native parser executable was not supplied")
    def run(raw):
        path=tmp_path/"native-test.nwgraph"
        path.write_text(raw,encoding="utf-8",newline="\n")
        return subprocess.run([binary,"digest",str(path)],capture_output=True,check=False)
    direct=" "*65536+"param"+" "*65536+"glare_windows "+'"'+("x"*262144)
    for raw in (direct,r'param "glare_wi\x6edows" 0','param "glare_windows" ""',
                'param glare_windows# comment'):
        r=run(raw)
        assert r.returncode and b"reserved for private" in r.stdout+r.stderr
    for raw in ('param\u2003glare_windows ""','param "glare_windows','param glare_windowsX',
                '# param glare_windows','param foo "param glare_windows"'):
        r=run(raw)
        assert b"reserved for private" not in r.stdout+r.stderr
    delayed=STOCK.replace("  param glare "," "*65536+"param"+"\t"*65536+"glare ",1)
    old,new=run(STOCK),run(delayed)
    assert old.returncode==new.returncode==0 and old.stdout==new.stdout
