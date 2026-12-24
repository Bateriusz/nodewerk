"""Private CAT routing controls; no product qualification or media build."""
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import shutil
import sys

from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw03_compiler as compiler
import nw06_catalog_recognition as catalog
import nw20_composition as composition


CASES = (
    ("samples/nw45-stairwell/nw45-stairwell.nwgraph", 13, 5, 1537168),
    ("fixtures/nw06/retained-clothing/mixed-return-fhd.nwgraph", 3, 2, 12749),
    ("fixtures/nw06/raster-lighting/source-room-film.nwgraph", 2, 2, 336849),
)


class CatalogRecognitionTests(unittest.TestCase):
    def set_attr(self, obj, key, value):
        target = patch.object(obj, key, value)
        target.start()
        self.addCleanup(target.stop)

    def temp_root(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        return Path(work.name)

    def test_stock_legacy_recognition_reuses_exact_own_peers(self):
        for case in CASES:
            with self.subTest(path=case[0]):
                self._stock_legacy_recognition_reuses_exact_own_peers(*case)
                self.doCleanups()

    def test_capture_bounds_fail_before_body_read_or_allocation(self):
        for bound in ("member", "raw", "kept", "scratch"):
            with self.subTest(bound=bound):
                self._capture_bounds_fail_before_body_read_or_allocation(bound)

    def _stock_legacy_recognition_reuses_exact_own_peers(self, path, occurrences, distinct, size):
        file = ROOT / path
        root = compiler.load_graph(file)
        actual_parse = compiler._read_catalog_graph
        parsed = {}
        def parse(account, *, source_name):
            assert source_name not in parsed
            result = actual_parse(account, source_name=source_name)
            parsed[source_name] = result.graph
            return result
        self.set_attr(compiler, "_read_catalog_graph", parse)
        out = catalog._recognize(root)
        assert (out.route, len(out.names), len(out.peers), out.raw_bytes) == (
            "captured-legacy", occurrences, distinct, size)
        assert len(parsed) == distinct
        assert out.retained_bytes > out.raw_bytes and out.lexical_peak > 0
        for peer in out.peers:
            assert peer.source == (file.parent / peer.name).read_bytes()
            assert peer.graph is parsed[peer.name]
        if "stairwell" in path:
            end = next(row for row in out.peers if row.name == "end-gallery.nwgraph")
            assert len(end.source) == 1118300 and end.kind == "sdf-candidate"
        if "mixed-return" in path:
            assert out.names[0] == out.names[2] != out.names[1]


    def test_default_stock_never_calls_private_recognizer(self):
        file = ROOT / CASES[1][0]
        def fail(_):
            raise AssertionError("ordinary composition activated the private CAT route")
        self.set_attr(catalog, "_recognize", fail)
        film = composition.read(compiler.load_graph(file))
        assert len(film.clips) == 3


    def test_typed_candidate_is_provisional_and_never_admits_geometry(self):
        import nw06_raster
        import nw06_retained
        import nw06_frame_color_source
        import nw13_film
        def fail(*args, **kwargs):
            raise AssertionError("private recognition materialized leaf semantics")
        for mod, name in ((nw06_raster, "read"), (nw06_retained, "read"),
                          (nw06_frame_color_source, "read"), (nw13_film, "section_scene_inputs")):
            self.set_attr(mod, name, fail)
        out = catalog._recognize(compiler.load_graph(ROOT / "samples/candytron/candytron.nwgraph"))
        assert out.route == "typed-candidate"
        assert (len(out.names), len(out.peers), out.raw_bytes) == (23, 17, 2780631)
        assert not hasattr(out, "valid") and not hasattr(out, "package")


    def test_framecolor_materializing_reader_is_private_deferral_only(self):
        import nw06_frame_color_source
        source = (ROOT / "fixtures/nwp-frame-color-resolve/authoring-source.nwgraph").read_text(
            encoding="utf-8")
        calls = []
        def check(graph):
            calls.append(graph)
            raise ValueError("sentinel semantic reader")
        self.set_attr(nw06_frame_color_source, "read", check)
        graph, diagnostics = compiler.parse_graph_text(source, _defer_source_admission=True)
        assert calls == [graph]
        assert any(d["code"] == "invalid_frame_color_source" for d in diagnostics)
        result = compiler._read_catalog_graph(catalog._ParserAccount(
            catalog._Budget(catalog._Limits()), source.encode("utf-8")), source_name="framecolor")
        assert result.graph is not None and not result.issues and len(calls) == 1
        with self.assertRaises(TypeError):
            compiler.validate_graph_document(result.graph, _catalog_recognition=True)
        with self.assertRaises(TypeError):
            compiler.parse_graph_text(source, _catalog_budget=True)

    def test_typed_budget_error_never_reenters_legacy(self):
        root = compiler.load_graph(ROOT / "samples/candytron/candytron.nwgraph")
        def deny(*args):
            raise ValueError("typed-only sentinel")
        self.set_attr(catalog, "_typed_score_limits", deny)
        with self.assertRaisesRegex(ValueError, "typed-only sentinel"):
            catalog._recognize(root)

    def test_guard_reaches_second_peer_before_any_parse(self):
        tmp_path = self.temp_root()
        original = ROOT / CASES[2][0]
        for path in original.parent.iterdir():
            if path.is_file():
                shutil.copyfile(path, tmp_path / path.name)
        root = compiler.load_graph(tmp_path / original.name)
        target = tmp_path / "source-room-linked.nwgraph"
        target.write_bytes(b"nwfx9-depth-study invalid-private\n" + b"~" * (512 * 1024))
        def fail(*args, **kwargs):
            raise AssertionError("parser started before complete raw negative guard")
        self.set_attr(compiler, "_read_catalog_graph", fail)
        with self.assertRaises(composition._Fx9LinkedRefusal):
            catalog._recognize(root)


    def test_not_applicable_root_and_invalid_peer_are_distinct(self):
        tmp_path = self.temp_root()
        theta = compiler.load_graph(ROOT / "samples/theta/theta.nwgraph")
        assert catalog._recognize(theta).route == "stock-root"
        original = ROOT / CASES[2][0]
        for path in original.parent.iterdir():
            if path.is_file():
                shutil.copyfile(path, tmp_path / path.name)
        root = compiler.load_graph(tmp_path / original.name)
        (tmp_path / "source-room-linked.nwgraph").write_text("bad-graph\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "invalid peer"):
            catalog._recognize(root)


    def _capture_bounds_fail_before_body_read_or_allocation(self, bound):
        options = dict(member=3, raw=3, kept=128 + 3, scratch=4096 + 3)
        options[bound] -= 1
        class NoBody:
            def readinto(self, _):
                raise AssertionError("buffer was allocated/read after denial")
        budget = catalog._Budget(replace(catalog._Limits(), **options))
        with self.assertRaisesRegex(ValueError, "CAT recognition"):
            budget.read_graph(NoBody(), 3)
        assert budget.active == 0


    def test_read_requests_are_bounded_and_file_growth_fails(self):
        class Recording(BytesIO):
            attempts = []
            def readinto(self, buffer):
                self.attempts.append(len(buffer))
                return super().readinto(buffer[:max(1, len(buffer) // 2)])
        data = b"x" * (2 * catalog._BLOCK + 25)
        stream = Recording(data)
        budget = catalog._Budget(catalog._Limits())
        assert budget.read_graph(stream, len(data)) == data
        assert max(stream.attempts) == catalog._BLOCK
        assert budget.active == 0
        with self.assertRaisesRegex(ValueError, "grew"):
            budget.read_graph(BytesIO(data), len(data)-1)
        with self.assertRaisesRegex(ValueError, "short"):
            budget.read_graph(BytesIO(data), len(data)+1)
        assert budget.active == 0


    def test_lexical_caps_and_same_stock_token_grammar(self):
        # Physical LF only, BOM/CR, unknown escapes and native hex unchanged.
        source = (ROOT / "fixtures/nw06/raster-lighting/source-room-linked.nwgraph").read_text(
            encoding="utf-8").replace("\n", "\r\n")
        a, d = compiler.parse_graph_text(source, _defer_source_admission=True)
        b = compiler._read_catalog_graph(catalog._ParserAccount(
            catalog._Budget(catalog._Limits()), source.encode("utf-8")), source_name="<memory>")
        assert a == b.graph and tuple(d) == b.issues
        for field, regex in (("line", "physical line"), ("lines", "physical line"),
                             ("nodes", "node budget"), ("tokens", "token budget")):
            budget = catalog._Budget(replace(catalog._Limits(), **{field: 1}))
            with self.assertRaisesRegex(ValueError, regex):
                compiler._read_catalog_graph(catalog._ParserAccount(budget, source.encode("utf-8")),
                                             source_name="<memory>")

    def test_raw_multibyte_line_exact_limit_and_plus_one(self):
        # Both texts have far fewer decoded characters than the byte limit.
        exact = b"#x" + "é".encode("utf-8") * ((512 * 1024 - 2) // 2)
        for data in (exact, exact+b"x"):
            account = catalog._ParserAccount(catalog._Budget(catalog._Limits()), data)
            if data is exact:
                assert len(account.decode()) < 512*1024 and account.longest == 512*1024
            else:
                with self.assertRaisesRegex(ValueError, "raw physical line byte"):
                    account.decode()
                assert account.arena == 0
        account = catalog._ParserAccount(catalog._Budget(catalog._Limits()), b"node "+b"x"*4097)
        with self.assertRaisesRegex(ValueError, "identifier/diagnostic expansion"):
            compiler._read_catalog_graph(account, source_name="giant-id")

    def test_score_uses_same_descriptor_chunk_budget_and_strict_json(self):
        class Recording(BytesIO):
            attempts = []
            def readinto(self, target):
                self.attempts.append(len(target))
                return super().readinto(target)
        data = b" "*65534+b"{}"
        account = catalog._Budget(catalog._Limits())
        stream = Recording(data)
        assert account.read_score(stream, 65536) == data
        assert stream.attempts == [16384] * 4
        with self.assertRaisesRegex(ValueError, "raw score budget"):
            account.read_score(Recording(data+b" "), 65537)
        with self.assertRaisesRegex(ValueError, "score grew"):
            account.read_score(Recording(data+b" "), 65536)
        for bad, why in ((b'{"version":2,"version":2}',"duplicate JSON key"),
                         (b'{"version":NaN}',"invalid JSON constant")):
            with self.subTest(data=bad), self.assertRaisesRegex(ValueError, why):
                catalog._score_form(bad)
        tmp = self.temp_root()
        (tmp/"sound.song.json").write_bytes(data)
        fstat = composition.os.fstat
        calls = []
        def switch(fd):
            calls.append(fd)
            rec = fstat(fd)
            if len(calls) == 2:
                from types import SimpleNamespace
                keys = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
                return SimpleNamespace(**{k:getattr(rec,k)+(1 if k=="st_ino" else 0) for k in keys})
            return rec
        self.set_attr(composition.os, "fstat", switch)
        with self.assertRaisesRegex(ValueError, "unstable composition score"):
            composition._file(tmp, "sound.song.json", ".song.json", max_bytes=65536,
                              _catalog_budget=catalog._Budget(catalog._Limits()))
        assert len(calls) == 2 and calls[0] == calls[1]

    def test_provisional_root_connected_and_shadow_render11_negative(self):
        root = compiler.load_graph(ROOT/"samples/candytron/candytron.nwgraph")
        first = next(n for n in root.nodes.values() if n.operator_id == "nw.film.clip_begin")
        broken = replace(root,nodes={**root.nodes,"spare":replace(first,node_id="spare")})
        with self.assertRaisesRegex(ValueError,"disconnected composition root"):
            catalog._recognize(broken)
        v1 = compiler.load_graph(ROOT/"samples/candytron/bunt.nwgraph")
        original = next(n for n in v1.nodes.values() if n.operator_id == "nw.render.raster_passes")
        bad = replace(v1,nodes={**v1.nodes,"shadow":replace(original,node_id="shadow",version="11.0.0")})
        with self.assertRaisesRegex(ValueError,"shadow Render11"):
            catalog._peer_kind(bad)

    def test_actual_loft_recipe_never_materializes_or_enters_cache(self):
        import section_loft
        raw = (ROOT/"fixtures/section_loft/vessel.nwgraph").read_bytes()
        count = section_loft.parse.cache_info()
        result = compiler._read_catalog_graph(catalog._ParserAccount(
            catalog._Budget(catalog._Limits()),raw),source_name="vessel")
        assert result.graph is not None and not result.issues
        assert section_loft.parse.cache_info() == count
        compiler.validate_graph_document(result.graph)
        assert section_loft.parse.cache_info() != count

    def test_peer_parser_memory_is_separate_from_aggregate(self):
        raw = (ROOT/"samples/nw45-stairwell/end-gallery.nwgraph").read_bytes()
        limits=catalog._Limits()
        account=catalog._ParserAccount(catalog._Budget(limits),raw)
        result=compiler._read_catalog_graph(account,source_name="stairwell")
        assert result.graph is not None and account.arena <= 32*1024**2
        for field, value, why in (("peer_arena",account.arena-1,"per-peer parser arena"),
                                  ("peer_scratch",account.budget.peak-1,"per-peer lexical scratch")):
            test_limits=replace(limits,**{field:value})
            with self.assertRaisesRegex(ValueError,why):
                compiler._read_catalog_graph(catalog._ParserAccount(catalog._Budget(test_limits),raw),
                                             source_name="stairwell")

    def test_stock_typed_node_port_verifier_refuses_actual_fx8_wrong_output(self):
        raw = (ROOT/"samples/candytron/blau_raum_fx8.nwgraph").read_bytes()
        source = raw.decode("utf-8")
        lines = source.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if " nw.render.present@" in line:
                j = next(k for k in range(i+1, len(lines)) if "input image " in lines[k])
                lines[j] = lines[j].rstrip().rsplit(".",1)[0]+".not_an_output\n"
                break
        else:
            raise AssertionError("missing FX8 Present")
        mutated = "".join(lines).encode()
        result = compiler._read_catalog_graph(catalog._ParserAccount(
            catalog._Budget(catalog._Limits()),mutated),source_name="bad-FX8")
        assert any(row["code"] == "unknown_output_port" for row in result.issues)

    def test_utf16_and_utf32_score_scan_stock_decoded_text(self):
        import json
        score = {"format":"nw13.instrument-sequence","version":2,
                 "escaped":'an escaped quote " and brackets '+('[[[\\' * 40)}
        for enc in ("utf-16","utf-16-be","utf-32","utf-32-be","utf-8-sig"):
            with self.subTest(enc=enc):
                raw=json.dumps(score).encode(enc)
                form, depth=catalog._score_form(raw)
                assert form == composition._json(raw) == score and depth == 1
                nested=('{"rows":'+'['*70+'0'+']'*70+'}').encode(enc)
                with self.assertRaisesRegex(ValueError,"score depth"):
                    catalog._score_form(nested)

    def test_large_valid_stock_root_is_excluded_before_cat_budget(self):
        root = compiler.load_graph(ROOT/"samples/theta/theta.nwgraph")
        source = root.source_text+"\n#"+("x"*128*1024)+"\n"
        huge = replace(root,source_text=source)
        assert catalog._recognize(huge).route == "stock-root"
        compose=next(n for n in huge.nodes.values() if n.operator_id == "nw.film.compose")
        bad=replace(compose,inputs={**compose.inputs,"titles":("no-such-title","out")})
        broken=replace(huge,nodes={**huge.nodes,compose.node_id:bad})
        with self.assertRaisesRegex(ValueError,"invalid composer edge"):
            catalog._recognize(broken)

    def test_positive_large_manifest_roster_before_private_caps(self):
        for label in ("rings","signal"):
            with self.subTest(label=label):
                path=ROOT/f"fixtures/whole_film/{label}.nwgraph"
                text=path.read_text()+"\n#"+("x"*128*1024)+"\n"
                root, diagnostics=compiler.parse_graph_text(text,source_name=str(path))
                assert root is not None and not diagnostics
                with patch.object(composition,"_file",side_effect=AssertionError("stock route opened a peer")):
                    assert catalog._recognize(root).route == "stock-root"
                clip=next(n for n in root.nodes.values() if n.operator_id == "nw.film.clip")
                for bad in ("../escape.production.json","not-a-film.txt","unsafe/peer.nwgraph"):
                    altered=replace(clip,params={**clip.params,"production":[bad]})
                    broken=replace(root,nodes={**root.nodes,clip.node_id:altered})
                    with self.assertRaisesRegex(ValueError,"unsafe composition source name"):
                        catalog._recognize(broken)

    def test_invocation_memory_cannot_be_reset_per_peer(self):
        root = compiler.load_graph(ROOT / CASES[2][0])
        done = catalog._recognize(root)
        # Same per-peer sizes, same source and scratch; only aggregate backing is reduced.
        with self.assertRaisesRegex(ValueError, "retained parser"):
            catalog._recognize(root, _limits=replace(catalog._Limits(), kept=done.retained_bytes - 1))
        with self.assertRaisesRegex(ValueError, "scratch"):
            catalog._recognize(root, _limits=replace(catalog._Limits(), scratch=done.lexical_peak - 1))


if __name__ == "__main__":
    unittest.main()
