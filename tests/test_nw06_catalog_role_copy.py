"""Private actual-role ASCII count, without a second encoded source copy."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw03_compiler as compiler
import nw06_catalog_emission as catalog
import nw06_raster_hierarchy_program as program
import nw06_raster_hierarchy_scene as scene


class RoleCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = compiler.load_graph(ROOT/"references/farbrausch/studies/candytron/bday-post/room.nwgraph")
        cls.scene = scene.read_scene(cls.doc)
        cls.expected = program.lower(cls.scene, cls.doc, (1920,1080))

    def test_exact_selected_ascii_source_reaches_actual_role(self):
        for lower, expected_entries, retained, scratch in (
            (program._lower_argument_slice, ["RasterArgumentsCS"], 292, 32),
            (program._lower_image_slice, ["RasterImageCS"]*2, 10612, 431744),
            (program._lower_image_argument_slice, ["RasterArgumentsCS","RasterImageCS","RasterImageCS"],
             10904, 431744),
        ):
            with self.subTest(lower=lower.__name__):
                size_at_role = program._source_role_bytes
                active = []
                normal = []
                def record(source, *, catalog_ascii_source):
                    entries = [r.generated.entry_point for r in self.expected.shaders if r.generated.hlsl == source]
                    (active if catalog_ascii_source else normal).append(entries[0])
                    return size_at_role(source, catalog_ascii_source=catalog_ascii_source)
                meter = catalog._SourceMeter(retained_limit=retained,scratch_limit=scratch)
                with patch.object(program,"_source_role_bytes",side_effect=record):
                    actual = lower(self.scene,self.doc,(1920,1080),meter)
                self.assertEqual(active,expected_entries)
                self.assertEqual(len(active)+len(normal),len(actual.shaders))
                self.assertEqual(actual,self.expected)
                self.assertEqual((meter.retained,meter.scratch,meter.peak_scratch),(retained,0,scratch))

    def test_stock_byte_count_for_non_ascii_and_selected_refusal(self):
        self.assertEqual(program._source_role_bytes("é",catalog_ascii_source=False),2)
        with self.assertRaisesRegex(ValueError,"exact ASCII"):
            program._source_role_bytes("é",catalog_ascii_source=True)

    def test_combined_failure_rolls_back_argument_and_preceding_image_roles(self):
        meter=catalog._SourceMeter(retained_limit=10903)
        with self.assertRaisesRegex(ValueError,"retained source"):
            program._lower_image_argument_slice(self.scene,self.doc,(1920,1080),meter)
        self.assertEqual((meter.retained,meter.scratch),(0,0))


    def test_failed_real_gradient_role_does_not_warm_global_coefficients(self):
        import nw06_raster_noise as noise
        doc = compiler.load_graph(ROOT/"samples/candytron/blau_raum_fx8.nwgraph")
        admitted = scene.read_scene(doc)
        before = noise.tables.cache_info()
        scratch = catalog._SourceMeter(retained_limit=82095)
        with patch.object(noise, "_private_hlsl", wraps=noise._private_hlsl) as private:
            with self.assertRaisesRegex(ValueError, "retained source"):
                program._lower_image_slice(admitted,doc,(1920,1080),scratch)
        self.assertGreater(private.call_count,0)
        self.assertEqual(noise.tables.cache_info(),before)
        self.assertEqual((scratch.retained,scratch.scratch),(0,0))


    def test_mutated_admitted_texture_fifth_lane_fails_before_formatter(self):
        from dataclasses import replace
        from copy import deepcopy
        doc = compiler.load_graph(ROOT/"samples/candytron/blau_raum_fx8.nwgraph")
        admitted = scene.read_scene(doc)
        textures=deepcopy(admitted.textures)
        textures[0]["layers"][0]["rgba8"] = (*textures[0]["layers"][0]["rgba8"],1)
        mutated=replace(admitted,textures=textures)
        meter=catalog._SourceMeter()
        with patch.object(program.shaders,"_image_parts",side_effect=AssertionError("mutated lane formatted")):
            with self.assertRaisesRegex(ValueError,"typed lanes"):
                program._lower_image_slice(mutated,doc,(1920,1080),meter)
        self.assertEqual((meter.retained,meter.scratch,meter.peak_scratch),(0,0,0))


    def test_packed_sine_amplitude_rejected_before_actual_layout_or_formatting(self):
        from dataclasses import replace
        from copy import deepcopy
        from nw06_raster_noise import sine_power_domain
        doc = compiler.load_graph(ROOT/"samples/candytron/blau_raum_fx8.nwgraph")
        admitted = scene.read_scene(doc)
        textures=deepcopy(admitted.textures)
        gradient=next(t["gradient_noise2d"] for t,v in zip(textures,admitted.texture_versions,strict=True)
                      if v==3 and t["gradient_noise2d"]["amplitude"]==1.140625)
        self.assertEqual((gradient["fadeoff"],gradient["octaves"]),(.5,3))
        self.assertTrue(sine_power_domain(1.140625,.5,3))
        gradient["amplitude"]=1.25
        self.assertFalse(sine_power_domain(1.25,.5,3))
        self.assertTrue(sine_power_domain(1023/1024*2,0.,1))
        self.assertFalse(sine_power_domain(1023/1024*2 + 2**-20,0.,1))
        mutated=replace(admitted,textures=textures)
        meter=catalog._SourceMeter()
        with patch.object(program,"mip_layout",side_effect=AssertionError("layout before image custody")), patch.object(
                program.shaders,"_image_parts",side_effect=AssertionError("source formatter before image custody")):
            with self.assertRaisesRegex(ValueError,"packed sine noise can leave the admitted power domain"):
                program._lower_image_slice(mutated,doc,(1920,1080),meter)
        self.assertEqual((meter.retained,meter.peak_scratch,meter.peak_metadata),(0,0,0))


    def test_constant_that_is_valid_in_binary64_but_not_emitted_binary32_refuses(self):
        from dataclasses import replace
        from copy import deepcopy
        from nw06_raster_noise import sine_power_domain
        from nw06_raster import f32
        doc = compiler.load_graph(ROOT/"samples/candytron/blau_raum_fx8.nwgraph")
        admitted = scene.read_scene(doc)
        textures=deepcopy(admitted.textures)
        gradient=next(t["gradient_noise2d"] for t,v in zip(textures,admitted.texture_versions,strict=True) if v==3)
        gradient.update(amplitude=1.1417414603033371,fadeoff=.4999997019767761,octaves=3)
        self.assertTrue(sine_power_domain(gradient["amplitude"],gradient["fadeoff"],3))
        packed=f32(gradient["amplitude"],0,1.25,"amplitude")
        self.assertEqual(program.shaders.bits(packed),0x3f922496)
        self.assertFalse(sine_power_domain(packed,gradient["fadeoff"],3))
        meter=catalog._SourceMeter()
        with patch.object(program,"mip_layout",side_effect=AssertionError("layout before image custody")), patch.object(
                program.shaders,"_image_parts",side_effect=AssertionError("source formatter before image custody")):
            with self.assertRaisesRegex(ValueError,"packed sine noise can leave the admitted power domain"):
                program._lower_image_slice(replace(admitted,textures=textures),doc,(1920,1080),meter)
        self.assertEqual((meter.retained,meter.peak_scratch,meter.peak_metadata),(0,0,0))


    def test_bad_width_rejected_before_actual_mip_layout(self):
        from dataclasses import replace
        from copy import deepcopy
        textures=deepcopy(self.scene.textures)
        textures[0]["width"]=1<<4096
        mutated=replace(self.scene,textures=textures)
        meter=catalog._SourceMeter()
        with patch.object(program,"mip_layout",side_effect=AssertionError("layout before image custody")):
            with self.assertRaisesRegex(ValueError,"typed lanes"):
                program._lower_image_slice(mutated,self.doc,(1920,1080),meter)
        self.assertEqual((meter.retained,meter.peak_scratch,meter.peak_metadata),(0,0,0))

    def test_mips_dispatch_and_image_share_owned_snapshot(self):
        from dataclasses import replace
        from copy import deepcopy
        from types import MappingProxyType
        textures=deepcopy(self.scene.textures)
        original=replace(self.scene,textures=textures)
        stock_mips=program.mip_layout
        stock_part=program.shaders._image_parts
        checked=[]
        def layout(texture):
            self.assertIs(type(texture),MappingProxyType)
            textures[0]["width"]=1<<4096
            return stock_mips(texture)
        def image_part(owned,index,**kwargs):
            self.assertIs(type(owned.textures[index]),MappingProxyType)
            self.assertEqual(owned.textures[index]["width"],self.scene.textures[index]["width"])
            checked.append(index)
            return stock_part(owned,index,**kwargs)
        meter=catalog._SourceMeter(metadata_limit=2*16384)
        with patch.object(program,"mip_layout",side_effect=layout), patch.object(
                program.shaders,"_image_parts",side_effect=image_part):
            result=program._lower_image_slice(original,self.doc,(1920,1080),meter)
        self.assertEqual(result,self.expected)
        self.assertEqual(checked,[0,1])
        self.assertEqual((meter.metadata,meter.peak_metadata,meter.retained),(0,32768,10612))
        with self.assertRaisesRegex(ValueError,"descriptor metadata limit"):
            program._lower_image_slice(self.scene,self.doc,(1920,1080),
                                       catalog._SourceMeter(metadata_limit=32767))


if __name__ == "__main__":
    unittest.main()
