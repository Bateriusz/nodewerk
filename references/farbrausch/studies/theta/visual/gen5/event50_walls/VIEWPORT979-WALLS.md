# Theta #414 viewport979 BWCityRectFB walls, detached editable assembly

Exact source input SHA abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48.
The two box records are 118876 and 118984 (all flags 15), their MatLinks
119316 and 119232 both select all faces and attach mat.BWCityRectFB.
Connected source branches through Mesh_Add 120368 then Mesh_Multiply
121660 (two placements per prototype, Y half-turn, no extrusion, UV
stride or random), scene 121848, identity scene transform 121904, viewport
979, Color982 and onward. Saved editor topology reached by adjacent input
pins and exact words, not inferred from proximity to a stock scene.
Source MatHack reaches no draw (werkkzeug3/genscene.cpp Init_Scene_MatHack).
Operators/tessellation mappings: werkkzeug3/werkops.cpp Cube 0x81,
Mesh_Add 0x92, Mesh_Multiply 0x95 and scene Add 0xc1/Transform 0xc3;
werkkzeug3/genmesh.cpp Mesh_Cube and Mesh_Multiply for flags/order.
Original source repo pin 8c8f82c2ae01133370e649bbc05916e7aceecadd.

Only geometry is admitted: through exact pinned stock retained-v2 assembly
parser and geometry kernel, four placements, 24 quads, 96 corners, one
canonical range of 48 triangles / 144 indices. Model is normalized /16 as
camera, source handedness and UV retained. A separately typed X reflection
plus winding belongs at bind time; never reflect twice. Squared half turn
here represented exactly as (-1,1,-1) no assumption about legacy trig crumbs.
Original scaled/wrapped UV is not divided by 16: UV SRT explicitly restores
scale after normalizing positions, matching all original geometry recipe
corner codes. Max U 400 / 496 for the two prototypes, reused unchanged.
Negative controls reject missing repeat, missing UV correction, wrong
half-turn and foreign material. No assertion about native float/triangle
layout or archived raster parity.

Unresolved appearance: material record 57868 declares TEX0 tex.CityWindows
and TEX1 tex.BWRect. The latter is already authored; original Tex0 Store is
58940, not reconstructed or traded for stock checker. Do not bind a proxy.
This is isolated source-reachable admitted geometry, not a renderable
.nwgraph, finished viewport979 or production dependency. It neither replaces
the remaining city/pipe/particle branches nor provides FrameColor/Gen10 and
does not advance coverage or modify shared runtime. Scope for next pass:
source Tex0 chain and typed actual material combine/fog/viewport route.

Replay: python3 -B viewport979_walls.py PINNED_INPUTS NEW_OUTPUT.json,
with authentic source .k, gen5_source_inputs.py, and exact five Nodewerk
modules declared inside viewport979_walls.py. Inputs from #414 pin
d32c229c618f95921598d54c14d6472275110205 (retained/raster modules in tools,
gen5_source_inputs.py from references/farbrausch/studies/theta/visual/gen5/source_inputs.py).
Archive contains none of those inputs, no audio, and no extracted texture.
Derived geometry recipes observe the existing Theta attribution CC BY-SA 3.0.
