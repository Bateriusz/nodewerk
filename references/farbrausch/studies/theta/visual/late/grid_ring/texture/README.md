# Generation 12: first-cut ring / primary surface

This source inspection at the first displayed sample of the original direct viewport 1815 (beat 512; 10,685,218 ticks) binds all 85 independently moving cube placements from the adjacent rig to the original primary procedural texture. It emits an ordinary editable 1920×1080, one-tick graph: it is not inserted into the visual master.

Supply the pinned original editable project locally. No original project bytes, baked textures, or duplicate version of the Tripod image recipe are stored here.

    python inspect_grid.py /path/to/theta.k --out /new/path/gen12-grid-inspection.nwgraph
    python tools/nodewerkc.py validate /new/path/gen12-grid-inspection.nwgraph

The generator walks the connected 1024² black base, ten ordered rectangular brushes, centered affine and named store; all operands must reproduce the existing editable `image_grid` in `samples/theta/tripod_array.nwgraph`. It reuses that recipe as a mesh-sampled primary image. Source transforms govern positions, not UVs. The camera, all 85×6 faces, two actual point-light colors, positions, gain, source shadow flags and ranges are sampled at the same clock. Geometric controls select the nearest cube face with the original camera ray, testing alternating saturated level-zero pigment near two separate lit cubes and an empty center ray. These are geometric, UV and light-incidence observations; they are not framebuffer readback.

Only original slot zero of `mat.grid` is represented. The separately linked `tex.griddark` at slot six is not replaced by a constant or by the primary texture. The available two-light inspection path does not represent the other ten original sources. It uses its own retained material and sampling program, not the complete historical material, shadow, compositing or filtered color response. The frozen pose is not an animated Gen12 clip; there is no Arrow, reflection history, scroller, audio, production activation or physical-GPU claim.
