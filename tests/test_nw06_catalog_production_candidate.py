"""Private rolling CAT ownership controls, not format/CI qualification."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import re
import weakref
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import nw03_compiler as compiler
import nw06_raster_hierarchy_catalog as quota
import nw20_whole_film as whole
from nw06_catalog_recognition import _Peer, _Recognition


def _role(source):
    return compiler.GeneratedShader("row","Role","cs_6_0",whole.FAMILY,source,(),"",())


class ProductionCandidateTests(unittest.TestCase):
    def test_existing_stock_rejects_complete_padded_sum_rolling_commits_actual(self):
        rows=tuple(quota.Reservation(i,"test","sha",8*quota.MIB,1,(i,)) for i in range(3))
        owners={i:i for i in range(3)}
        with self.assertRaisesRegex(compiler.CompilerError,"complete reservation"):
            with quota.CatalogPlan((1920,1080),rows,owners).preparing(0):
                self.fail("stock guard entered production")
        plan=quota._RollingCatalogPlan((1920,1080),rows,owners)
        plan.initialize()
        for i in range(3):
            with plan.preparing(i):
                roles=(_role("abc"),)
            plan.accept(i,roles)
            plan.reused(i)
        receipt=plan.finish({"SHDR":3})
        self.assertEqual((receipt["version"],receipt["actual_source_bytes"]), (3,9))
        self.assertIsNone(receipt["reserved_source_bytes"])
        self.assertEqual(receipt["preflight_bank_ceiling_sum"],24*quota.MIB)

    def test_stock_per_bank_commit_and_remaining_headroom_still_fail(self):
        rows=(quota.Reservation(0,"test","sha",8,1,(0,)),
              quota.Reservation(1,"test","sha",8*quota.MIB,1,(1,)),
              quota.Reservation(2,"test","sha",3,1,(2,)))
        plan=quota._RollingCatalogPlan((1920,1080),rows,{i:i for i in range(3)})
        with patch.object(quota,"MASTER_SOURCE_LIMIT",8*quota.MIB+5):
            with plan.preparing(0):
                first=(_role("abcdef"),)
            plan.accept(0,first)
            with self.assertRaisesRegex(compiler.CompilerError,"bounded next bank"):
                with plan.preparing(1):
                    self.fail("producer reached")
            with plan.preparing(2):
                wrong=(_role("1234"),)
            with self.assertRaisesRegex(compiler.CompilerError,"above"):
                plan.accept(2,wrong)
            self.assertEqual(plan.actual_bytes,6)
            self.assertNotIn(2,plan.accepted)

    def test_linked_final_cage_charge_refuses_before_append(self):
        import nwp_raster_cage as cage
        ledger=whole._LinkedParameterLedger()
        record=whole.param(60,"nw.buffer.init.60",cage.VERTEX_TYPE,b"abcd")
        with patch.object(cage,"MAX_PAYLOAD_BYTES",7):
            ledger.append(record)
            self.assertEqual((len(ledger),ledger.cage_bytes),(1,4))
            with self.assertRaisesRegex(ValueError,"retained PARM or cage payload"):
                ledger.append(record)
        self.assertEqual((len(ledger),ledger.cage_bytes),(1,4))
        self.assertEqual(ledger.bytes,whole.nwp.parameter_section_bytes(ledger))

    def test_mutated_walk_sdf_count_refuses_before_stock_geometry_or_scene(self):
        import nw13_film
        import nw20_composition as composition
        stock=Path(__file__).resolve().parents[1]/"samples/candytron/walk_scene_fx2.nwgraph"
        text=stock.read_text()
        child,diag=compiler.parse_graph_text(text,source_name=str(stock),_defer_source_admission=True)
        self.assertEqual(diag,[])
        actual=next(n for n in child.nodes.values() if n.operator_id=="nw.shader.film")
        scene=json.loads(actual.params["scene"][0])
        base=scene["objects"][0]
        scene["objects"]=[{**base,"id":f"{base['id']}_{i}"} for i in range(25)]
        actual.params["scene"]=[json.dumps(scene,separators=(",",":"))]
        self.assertLess(len(actual.params["scene"][0]),192*1024)
        with patch.object(nw13_film,"graph_geometry",side_effect=AssertionError("geometry expanded")), patch.object(
                nw13_film.scenes,"compile_scene",side_effect=AssertionError("scene compiled")):
            with self.assertRaisesRegex(ValueError,"prospective workload"):
                composition._admit_linked_graph(child,1920,1080,catalog=True)

    def test_real_aba_one_live_semantic_owner_and_complete_plan_first(self):
        import nw13_audio
        import nw20_composition as composition
        root=Path(__file__).resolve().parents[1]
        master=(root/"samples/candytron/candytron.nwgraph").read_text()
        match=re.search(r"(?m)^node (\w+) nw.film.clip_begin@",master)
        self.assertIsNotNone(match)
        preceding=match.group(1)
        prefix=master[:master.index("\nnode ",match.start()+5)]
        with TemporaryDirectory() as d:
            base=Path(d)
            song=(root/"samples/candytron/neutral-clock.song.json")
            data=json.loads(song.read_text())
            self.assertEqual(data["format"],"nw13.instrument-sequence")
            data["duration_ticks"]=1200
            for track in data["tracks"]:
                track["notes"]=[{**track["notes"][0],"duration":24,"tick":0}]
            (base/"private.song.json").write_text(json.dumps(data))
            audio=nw13_audio.compile_to_nwas(data,max_encoded_bytes=whole.nwp.MAX_SECTION_BYTES)
            (base/"a.nwgraph").write_bytes((root/"samples/candytron/bday.nwgraph").read_bytes())
            source=root/"references/farbrausch/studies/candytron/bday-post/room.nwgraph"
            scene,diag=compiler.parse_graph_text(source.read_text(),_defer_source_admission=True)
            self.assertEqual(diag,[])
            cam=next(n for n in scene.nodes.values() if n.operator_key=="nw.camera.tracked@4.0.0")
            recipe=json.loads(cam.params["recipe"][0])
            recipe.update(clock={"numerator":1,"denominator":1,"samples_per_beat":1},windows=[{
                "local_begin":0,"local_end":400,"master_begin":400,
                "cut_begin_q16":400*65536,"cut_end_q16":800*65536}])
            cam.params["recipe"]=[json.dumps(recipe,separators=(",",":"))]
            next(n for n in scene.nodes.values() if n.operator_key=="nw.render.raster_passes@11.0.0"
                 ).params["duration_ticks"]=["400"]
            (base/"b.nwgraph").write_text(compiler.emit_semantic_graph_text(scene))
            pieces=[prefix]
            for i,name in enumerate(("a.nwgraph","b.nwgraph","a.nwgraph")):
                pieces.append(f'node c{i} nw.film.clip@1.0.0 frequency=initialization residency=logical\n'
                              f'  input previous {preceding}.out\n  param label "clip {i}"\n'
                              f'  param production "{name}"\n  param duration 400\n  param local_start 0')
                preceding=f"c{i}"
            pieces.extend((
                "node t nw.film.title_begin@1.0.0 frequency=initialization residency=logical",
                'node s nw.film.score@1.0.0 frequency=initialization residency=logical\n'
                f'  param source "private.song.json"\n  param sha256 "{hashlib.sha256(audio).hexdigest()}"',
                "node master nw.film.compose@1.0.0 frequency=initialization residency=logical\n"
                f"  input clock clock.out\n  input clips {preceding}.out\n  input titles t.out\n  input score s.out",
            ))
            graph=base/"sample.nwgraph"
            graph.write_text("\n".join(pieces)+"\n")
            document,diag=compiler.parse_graph_text(graph.read_text(),source_name=str(graph))
            self.assertEqual(diag,[])
            with patch.object(quota,"MASTER_ROLE_LIMIT",256), patch.object(composition,"_admit_linked_graph",
                       side_effect=AssertionError("semantic read before complete owner preflight")):
                with self.assertRaisesRegex(compiler.CompilerError,"complete prospective role"):
                    whole._catalog_production_candidate(document)
            actual=composition._admit_linked_graph
            active=[]
            def watch(child,*args,**kwargs):
                self.assertTrue(all(ref() is None for _,ref in active),
                                "an earlier bank still owns a materialized scene")
                duration,scene=actual(child,*args,**kwargs)
                active.append((child.source_name,weakref.ref(scene)))
                return duration,scene
            import nw06_catalog_link_receipt as linked
            from dataclasses import replace
            witness={}
            def verify(program,film,typed,receipt):
                witness.update(film=film,typed=typed)
                return real_verify(program,film,typed,receipt)
            real_verify=linked.verify
            with patch.object(composition,"_admit_linked_graph",side_effect=watch), patch.object(
                    linked,"verify",side_effect=verify):
                program,receipt=whole._catalog_production_candidate(document)
            observed=receipt["independent_link_owners"]
            self.assertEqual([bank["first_occurrence"] for bank in observed["ordered_banks"]],[0,1,None])
            self.assertEqual(observed["source_bytes"],receipt["actual_source_bytes"])
            # Both roots really exist; only one belongs to the source role
            # declared by this actual production's pre-relocation typed leaf.
            first=(observed["ordered_banks"][0]["pipeline_root_bindings"][0][0])
            unrelated=(observed["ordered_banks"][1]["pipeline_root_bindings"][0][1])
            changed=list(program[2])
            root_ix=next(i for i,op in enumerate(changed) if op.opcode in
                         ("init.create_pipeline","init.create_graphics_pipeline_state") and op.operands[0].value==first)
            create=changed[root_ix]
            changed[root_ix]=replace(create,operands=tuple(replace(a,value=unrelated) if a.type=="root_signature_ref"
                                                          else a for a in create.operands))
            with self.assertRaisesRegex(ValueError,"pipeline differs from its source-owned root"):
                real_verify((*program[:2],changed,*program[3:]),witness["film"],witness["typed"],receipt)
            changed=list(program[5])
            original=changed[0]
            text=original.hlsl
            mutated=(" " if text[0]!=" " else "a")+text[1:]
            changed[0]=replace(original,hlsl=mutated)
            with self.assertRaisesRegex(ValueError,"ordered role identity differ"):
                real_verify((*program[:5],changed,program[6]),witness["film"],witness["typed"],receipt)
            changed=list(program[3])
            ix=next(i for i,op in enumerate(changed) if any(a.type=="shader_ref" for a in op.operands))
            cross=observed["ordered_banks"][1]["first_shader"]
            changed[ix]=replace(changed[ix],operands=tuple(replace(a,value=cross) if a.type=="shader_ref" else a
                                                          for a in changed[ix].operands))
            with self.assertRaisesRegex(ValueError,"FRAME changes a pre-relocation typed owner reference"):
                real_verify((*program[:3],changed,*program[4:]),witness["film"],witness["typed"],receipt)
            for opcode in ("frame.set_graphics_root_signature","frame.set_indexed_mesh"):
                changed=list(program[3])
                first_ix=next(i for i,op in enumerate(changed) if op.opcode==opcode)
                start_b=next(i for i,op in enumerate(changed) if op.opcode=="frame.select_cue"
                             and op.operands[0].value==400)
                other=next(op for op in changed[start_b:] if op.opcode==opcode)
                first_op=changed[first_ix]
                self.assertNotEqual(first_op.operands[0].value,other.operands[0].value)
                changed[first_ix]=replace(first_op,operands=(other.operands[0],*first_op.operands[1:]))
                with self.subTest(opcode=opcode), self.assertRaisesRegex(ValueError,"FRAME changes a pre-relocation"):
                    real_verify((*program[:3],changed,*program[4:]),witness["film"],witness["typed"],receipt)
            for segment,opcode,wanted,new,reason in (
                    (2,"init.dispatch",lambda op:op.operands[0].value>1,1,"INIT changes"),
                    (3,"frame.dispatch",lambda op:op.operands[0].value>1,1,"FRAME changes"),
                    (3,"frame.set_graphics_descriptor_table",lambda op:op.operands[0].value==1,0,"FRAME changes"),
                    (3,"frame.set_descriptor_table",lambda op:op.operands[-1].value==8,1,"compositor or shared")):
                changed=list(program[segment])
                ix=next(i for i,op in enumerate(changed) if op.opcode==opcode and wanted(op))
                op=changed[ix]
                changed[ix]=replace(op,operands=(replace(op.operands[0],value=new),*op.operands[1:]))
                body=(*program[:segment],changed,*program[segment+1:])
                with self.subTest(opcode=opcode), self.assertRaisesRegex(ValueError,reason):
                    real_verify(body,witness["film"],witness["typed"],receipt)
            for opcode in ("init.create_resource","init.upload_resource"):
                changed=list(program[2])
                ix=next(i for i,op in enumerate(changed) if op.opcode==opcode and op.operands[0].value==8)
                op=changed[ix]
                changed[ix]=replace(op,operands=(replace(op.operands[0],value=1),*op.operands[1:]))
                with self.subTest(opcode=opcode), self.assertRaisesRegex(ValueError,"shared INIT changes"):
                    real_verify((*program[:2],changed,*program[3:]),witness["film"],witness["typed"],receipt)
            changed=list(program[3])
            selector=changed[0]
            self.assertEqual((selector.operands[0].type,selector.operands[0].value),("u32",0))
            changed[0]=replace(selector,operands=(replace(selector.operands[0],type="resource_ref"),*selector.operands[1:]))
            with self.assertRaisesRegex(ValueError,"changed typed authored cut"):
                real_verify((*program[:3],changed,*program[4:]),witness["film"],witness["typed"],receipt)
            self.assertEqual([name for name,_ in active],["a.nwgraph","b.nwgraph"])
            self.assertTrue(all(ref() is None for _,ref in active))
            self.assertEqual([r["occurrences"] for r in receipt["banks"]],[[0,2],[1],[]])
            self.assertEqual(receipt["actual_parameter_bytes"],whole.nwp.parameter_section_bytes(program[1]))

    def test_unsupported_emitter_refuses_before_materialization(self):
        import nw06_catalog_recognition as ingress
        import nw20_composition as composition
        f=Path(__file__).resolve().parents[1]/"samples/candytron/bday.nwgraph"
        child,issues=compiler.parse_graph_text(f.read_text(),source_name=f.name,_defer_source_admission=True)
        self.assertEqual(issues,[])
        peer=_Peer(f.name,b"","sha",child,"raster12.0.0",(0,0,0))
        candidate=_Recognition("typed-candidate",(f.name,),(peer,))
        with patch.object(ingress,"_recognize",return_value=candidate), patch.object(
                composition,"_read",side_effect=AssertionError("unexpected materialization")):
            with self.assertRaisesRegex(ValueError,"unsupported private CAT raster emitter"):
                whole._catalog_production_candidate(child)


if __name__=="__main__":
    unittest.main()
