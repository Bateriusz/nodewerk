# Gen12: the direct-view grid ring, separate from the Arrow emitters

The [editable rig](gen12-grid-ring.rig.json) and [assembler](grid_ring.py) reconstruct the 85 moving cubes that share viewport 1815 with the 178 Arrow owners on beats **[512,592)**. They are separate branches of the source scene Add at byte 214364. Authoring inputs are derived from the [pinned final project](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k); the source project itself is not copied. The physically different viewport arm before beat 512 is excluded.

* Source Cube 207972 (1×1×1, flags 11) → size ×2 → receiver mat.grid at 208736. Retain all six UV charts and the 24 per-face corners, including horizontal U wrap and seams.
* 209220 replaces the cube's Z rotation with a quarter-turn per **global** beat. 211688 translates the incoming geometry to Z=−75.294998 and Y=0.5+0.707105994 × cubehuepf.y(frac(globalBeat + 1)). The source has a cubic three-key bounce with the middle knot at 0.693359375. The motion editors’ nearby, unconnected event-time boxes do not feed those stores.
* Source SceneMultiply 213228 draws the identity *first*, then iterates 85 poses with step **0.011999998241662979** turns about Y. It does *not* fit a circle with a step of 1/85. Outer 214140 adds the group’s 0.004000000189989805 turns per global beat and translation −11.10999966 Y. The static table describes program parameters; snapshots are normal editable Nodewerk assembly@2, reconstructed on demand, not saved meshes or a table of baked frames.
* mat.grid names tex.grid and tex.griddark. Neither an emissive cube nor default gray lighting is the original draw. This increment does not insert a proxy into the master, claim a full material, or credit new time coverage. Its original color/pass blending, interactions with Arrow geometry, and any native/RTX appearance remain separate. Centers inside the projected camera image below are not evidence of final visibility once other geometry/lighting is present.

From the repo root, with the credited submodule initialized:
```sh
D=references/farbrausch/studies/theta/visual/late/grid_ring
SOURCE=references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k
python -B "$D/grid_ring.py" "$SOURCE"
python -B "$D/grid_ring.py" "$SOURCE" --snapshot 10699688 --out /tmp/scene-1815-grid.assembly.json
```
For four direct-view sample times, the independent formula checks 8,160 transformed face corners, ordered material/instance and unchanged UV, and the 510 faces/1,020 triangles of each realized ring; maximum observed error 1.43×10⁻⁶ world units. Inside the camera (center only, within the non-letterbox test area) are 25/25/26/24 of the 85 centers, respectively. Neither timed GPU rendering nor an exact historical sampler has been tested. Source [scene multiply semantics](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genscene.cpp#L386-L406). [Attribution and CC BY-SA 3.0 terms](../../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content).
