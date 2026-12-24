# Gen12: editable Arrow particle prototype

[arrow.assembly.json](arrow.assembly.json) is the source mesh for particle
operator 1811, including its **pre-emitter** scale and orientation, not a
particle cloud, a completed shot or a first-frame image. It uses the same
ordinary Nodewerk assembly6 capped-cylinder and selected-transform operators
as Tripod Array, **not** Tripod's geometry, material, camera or animation.
Neither a frame texture nor a new engine operator is required for this leaf.

The pinned [Theta final 1.01 project][project] has these two paths, in
the original left-to-right Add order:

* Shaft: Cylinder 1838 (three sides, one height segment, both caps, centered
  origin), scaled by .5 in 1841.
* Head: same cylinder parameters in 1826. Select Cube 1831 selects the
  upper ring only. Transform 1837 shrinks X/Z there to .001, leaving the
  cap finite, then 1842 raises the whole piece by .75 source unit.
* 1843 adds both meshes. 1847 centers **their combined bounds**, not each
  part. The translation is (0,−.5,+.125) because the triangle ring is
  asymmetric in Z. 1849 gives both pieces material 1839/pass 0; the
  material names no texture and its source color word 28 is 0xff000000.
  SmAngle 1851 with parameter zero follows the binding. Store 1852 is
  loaded by 1788, scaled by 1793 (~2.19), then pitched +¼ turn in 1801.
  The checked-in recipe ends at that local-space input to the emitter.
* The original particle operator takes the mesh as its first input. Its
  saved count is 178; **the recipe does not draw 178 instances**. It does
  not claim their seeded locations, their evolution, pixel visibility
  against other layers or historical material parity. Scene 1813 feeds
  the two view branches of events 1829 and 1830. Their saved windows are
  [448,512) and [512,592); no time is credited to the contiguous master.

From the repository root with the licensed submodule initialized:

    python references/farbrausch/studies/theta/visual/late/arrow.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k --check-link

Checks the pinned project, source wiring and events, rebuilds both parts
and checks 12 positions (against an independent ring/transform equation),
10 source faces, their winding, and 16 output triangles. The stock RPG1
reader accepts the 784-byte operand before and after owner relocation.
The optional test attaches it to the geometry port of a temporary copy of
the existing Tripod carrier, rebinds the material owner, and runs stock
composition validation through a one-cue silent master. Its material,
camera and clock are **test fixtures**. The result is structural linkage,
not a new master cue, GPU compilation, playback or fidelity evidence.
The production and study masters, original Gen10/Event 50 history, scroll,
#139 camera bank, and separate [592,609) segment are unchanged.

Adapted from [Farbrausch][project]; [attribution and CC BY-SA 3.0
terms](../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content).

[project]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k
