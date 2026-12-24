"""Opt-in full-duration source-carrier variant controls (no whole-film link)."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from prepare import prepare, ROOT
from prepare_carriers import (prepare_variant, CARRIERS, OLD_NAME, NEW_NAME, NEW_SHA,
                              BDAY, BDAY_OLD, BDAY_NEW, BDAY_SHA)
sys.path.insert(0, str(ROOT / "tools"))
from nw08_editor import GraphEditorSession
from nw06_source_tcb import read_curve, evaluate_q16
from nw06_raster_hierarchy_post import read_layers


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class CarrierVariant(unittest.TestCase):
    def test_variant_exact_peers_and_motion(self):
        expected = {
            24: (5541693, "ba71893de29ce0a2c9f9348a6b3575d8f295af1ba2e6612d8c53cf0206e2fc23"),
            25: (5777597, "f36c31c4222f852133e31af2537c59a75b9cb2cca35f8e13191983e05212755c"),
        }
        with TemporaryDirectory() as temp:
            for count, (end, expected_sha) in expected.items():
                control, output = Path(temp)/f"control{count}", Path(temp)/f"variant{count}"
                prepare(count, control)
                prepare_variant(count, output)
                m = output/"candytron.nwgraph"
                self.assertEqual(digest(m), expected_sha)
                names = {p.name for p in control.iterdir()}
                self.assertEqual({p.name for p in output.iterdir()}, names-{OLD_NAME}|{NEW_NAME})
                for name in names-{OLD_NAME,"candytron.nwgraph"}:
                    self.assertEqual((control/name).read_bytes(), (output/name).read_bytes())
                self.assertEqual(digest(output/NEW_NAME), NEW_SHA)
                src = GraphEditorSession.open(control/"candytron.nwgraph")
                variant = GraphEditorSession.open(m)
                self.assertEqual((variant.timeline_duration(), variant.last_drawable_tick()), (end,end-1))
                self.assertEqual(set(src.document.nodes),set(variant.document.nodes))
                start = 0
                for i in range(1,count+1):
                    node = f"clip_{i:02}"
                    a,b = src.node(node),variant.node(node)
                    self.assertEqual(a.inputs,b.inputs)
                    if i==18:
                        self.assertEqual(variant.parameter(node,"production"),(NEW_NAME,))
                        self.assertEqual(src.parameter(node,"production"),(OLD_NAME,))
                        self.assertEqual(variant.parameter(node,"label"),("18 blau_raum_fx9 - original carrier banks only",))
                        self.assertEqual({k:v for k,v in a.params.items() if k not in {"label","production"}},
                                         {k:v for k,v in b.params.items() if k not in {"label","production"}})
                        self.assertEqual(start,3914912)
                    else:
                        self.assertEqual(a.params,b.params)
                    start += int(b.params["duration"][0])
                    if i==18:self.assertEqual(start,4014455)
                self.assertEqual(start,end)
                for name in set(src.document.nodes)-{f"clip_{n:02}" for n in range(1,count+1)}:
                    self.assertEqual(src.node(name).params,variant.node(name).params)
                    self.assertEqual(src.node(name).inputs,variant.node(name).inputs)
                # Actual leaf, not historic stand-in. Source window and both
                # independent owner curves retain changing values at the original clocks.
                leaf = GraphEditorSession.open(output/NEW_NAME)
                camera=json.loads(leaf.parameter("camera","recipe")[0]); window,=camera["windows"]
                self.assertEqual(window,dict(local_begin=0,local_end=99543,master_begin=3914912,
                                             cut_begin_q16=11759616,cut_end_q16=12058624))
                clock=camera["clock"]
                self.assertEqual(clock,dict(numerator=147,denominator=160,samples_per_beat=20045))
                phases=[]
                for tick in (3914912,3964683,4014454):
                    beat=tick*clock["numerator"]//clock["denominator"]*65536//clock["samples_per_beat"]
                    phases.append((beat-window["cut_begin_q16"])*65536//(window["cut_end_q16"]-window["cut_begin_q16"]))
                self.assertEqual(phases,[0,32767,65535])
                self.assertEqual(leaf.parameter("viewport","duration_ticks"),("99543",))
                motions=[]
                for owner in ("carrier_0","carrier_1"):
                    data=json.loads(leaf.parameter(owner,"transforms")[0])
                    curve=read_curve(data["position_curve"],"carrier motion",result_bound=128)
                    ys=[evaluate_q16(curve,p)[1] for p in phases]
                    self.assertEqual(len(set(ys)),3)
                    self.assertEqual(ys,sorted(ys))
                    motions.append(ys)
                self.assertNotEqual(*motions)
                self.assertEqual(motions, [[-131594, 258795, 649195], [-457738, 205282, 868323]])
                old=variant.semantic_digest
                self.assertTrue(variant.set_parameter("clip_18","label","temporary edit").valid)
                self.assertNotEqual(variant.semantic_digest,old)
                variant.undo()
                self.assertEqual(variant.semantic_digest,old)
                saved=variant.save(output/"editor-roundtrip.nwgraph")
                self.assertEqual(GraphEditorSession.open(saved).semantic_digest,old)

    def test_cumulative_actual_bday_entry_and_post(self):
        expected = {
            24: (5541693, "f974db246c2ade1b0e2c84a315e5f3e0eec266e12ef85120bd688fd0a0eb2b79"),
            25: (5777597, "4458c258823a02bfff331dab5ccc08306f1dd200b89574d0a52e13578c05d15e"),
        }
        with TemporaryDirectory() as temp:
            for count, (end, expected_sha) in expected.items():
                control, output = Path(temp)/f"control{count}", Path(temp)/f"bday{count}"
                prepare_variant(count, control)
                prepare_variant(count, output, bday_post=True)
                m = output/"candytron.nwgraph"
                self.assertEqual(digest(m), expected_sha)
                names = {p.name for p in control.iterdir()}
                self.assertEqual({p.name for p in output.iterdir()}, names-{BDAY_OLD}|{BDAY_NEW})
                for name in names-{BDAY_OLD,"candytron.nwgraph"}:
                    self.assertEqual((control/name).read_bytes(), (output/name).read_bytes())
                self.assertEqual(digest(output/BDAY_NEW), BDAY_SHA)
                src = GraphEditorSession.open(control/"candytron.nwgraph")
                variant = GraphEditorSession.open(m)
                self.assertEqual((variant.timeline_duration(), variant.last_drawable_tick()), (end,end-1))
                self.assertEqual(set(src.document.nodes),set(variant.document.nodes))
                start = 0
                for i in range(1,count+1):
                    node = f"clip_{i:02}"
                    a,b = src.node(node),variant.node(node)
                    self.assertEqual(a.inputs,b.inputs)
                    if i==22:
                        self.assertEqual(variant.parameter(node,"production"),(BDAY_NEW,))
                        self.assertEqual(src.parameter(node,"production"),(BDAY_OLD,))
                        self.assertEqual(variant.parameter(node,"label"),("22 bday - original entry room and post, scale held",))
                        self.assertEqual({k:v for k,v in a.params.items() if k not in {"label","production"}},
                                         {k:v for k,v in b.params.items() if k not in {"label","production"}})
                        self.assertEqual(start,5061704)
                    else:
                        self.assertEqual(a.params,b.params)
                    start += int(b.params["duration"][0])
                    if i==22:self.assertEqual(start,5353516)
                self.assertEqual(start,end)
                for name in set(src.document.nodes)-{f"clip_{n:02}" for n in range(1,count+1)}:
                    self.assertEqual(src.node(name).params,variant.node(name).params)
                    self.assertEqual(src.node(name).inputs,variant.node(name).inputs)
                leaf = GraphEditorSession.open(output/BDAY_NEW)
                camera=json.loads(leaf.parameter("camera","recipe")[0]); window,=camera["windows"]
                self.assertEqual(window,dict(local_begin=0,local_end=291812,master_begin=5061704,
                                            cut_begin_q16=15204352,cut_end_q16=16080896))
                self.assertEqual(camera["clock"],dict(numerator=147,denominator=160,samples_per_beat=20045))
                self.assertEqual(leaf.parameter("viewport","duration_ticks"),("291812",))
                # Actual scope: room scale held at the exact original entry,
                # animated post survives; no unreviewed dynamic-scale field.
                transform=json.loads(leaf.parameter("room_motion","transforms")[0])
                self.assertEqual(set(transform),{"stages"})
                self.assertEqual(transform["stages"][0]["scale"],[325376/65536,661504/65536,711168/65536])
                self.assertEqual(sorted(k for k in leaf.document.nodes if k.startswith("light_")),["light_0","light_1","light_2"])
                post=json.loads(leaf.parameter("viewport","rgb_filter")[0])
                self.assertEqual((post["pool_extent"],[p["weight_code"] for p in post["passes"]],
                                  post["subtract_rgb8"],post["tint_gain_code"],post["merge"]),
                                 ([256,256],[64,110,64,64,64,87],[32,121,125],340,"add"))
                layer,=read_layers(json.loads(leaf.parameter("viewport","screen_layers")[0]))
                self.assertEqual(layer.blend,"add")
                phases=[(tick*147//160*65536//20045-15204352)*65536//(16080896-15204352)
                        for tick in (5061704,5207610,5353515)]
                self.assertEqual(phases,[0,32768,65535])
                self.assertEqual([evaluate_q16(layer.color,p) for p in phases],
                                 [(4096,0,0),(-3509,-5264,-5264),(112624,112624,112624)])
                old=variant.semantic_digest
                self.assertTrue(variant.set_parameter("clip_22","label","temporary edit").valid)
                self.assertNotEqual(variant.semantic_digest,old)
                variant.undo()
                self.assertEqual(variant.semantic_digest,old)
                saved=variant.save(output/"editor-roundtrip.nwgraph")
                self.assertEqual(GraphEditorSession.open(saved).semantic_digest,old)

    def test_input_refusals(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            bad=root/"bad.nwgraph"
            bad.write_bytes(CARRIERS.read_bytes()+b"\n# drift\n")
            out=root/"new"
            with self.assertRaises(ValueError):
                prepare_variant(25,out,carriers=bad)
            self.assertFalse(out.exists())
            bad.write_bytes(BDAY.read_bytes()+b"\n# drift\n")
            with self.assertRaises(ValueError):
                prepare_variant(25,out,bday_post=True,bday=bad)
            self.assertFalse(out.exists())
            out.mkdir()
            with self.assertRaises(FileExistsError):
                prepare_variant(25,out)
            self.assertEqual(list(out.iterdir()),[])
            with self.assertRaises(ValueError):
                prepare_variant(23,root/"invalid")


if __name__ == "__main__":
    unittest.main()
