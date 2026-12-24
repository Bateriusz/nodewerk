# Gen12: two editable source cameras, not one repeated take

[gen12-cameras.json](gen12-cameras.json) contains two ordinary Common
`shots` records to use in their respective scene graphs. Both preserve
the camera movement of the configured mono view **before** blur, compositing
or scene geometry. No historical texture is used or inferred.

| Source viewport | Master interval at 138 BPM | 48 kHz samples | Source event interval |
|---|---|---|---|
| 1816 · Generation 12 | [448,512) | [9349566,10685218) | [0,1] |
| 1815 · Generation 12 Ende | [512,592) | [10685218,12354783) | [0,.202000007] |

The two [original project][project] viewport payloads are byte-identical:
ops 1816 and 1815 each have 26 animation boxes, but only four reachable
parameter stores. Their parents do **not** give them the same time. Gate
1829 sets the normalized phase over 64 beats; 1830 resets it, mapping its
80 beats to the first ~20.2% of the original motion. The expression uses
the [event's own remap][event], not frame-global beat register 15.
Following only the active VM ancestry:

* X = −94.495 cos(2π(campostime1(p).x + .013)), Z = +94.945 sin of the
  same argument. The angle comes from the original three-key nonuniform
  cubic. The displayed coordinates reflect X and scale by 1/16 in the
  same convention as the existing [Gen10 camera](../gen10/travel_camera.py).
* Y is the **Y** channel of the linear `camy` spline (not its more
  intricate Z). `camrot12` animates pitch and yaw but never roll, so the
  reflected forward direction and world up can be represented without
  the reserved camera-bank work. A disconnected `camposg12` load does
  not modify a stored camera parameter.
* Saved zoom is approximately .68 on both axes. With the 16:9 player
  configuration, authored 1920×960 letterboxed viewport and source aspect
  2, the stock full-frame lens has nominal vertical FOV 79.1955°. This is
  a slope match, not a reconstruction of archived framebuffer placement,
  half-pixel bias, post-processing or depth precision. Clips are half-open;
  an extra non-presented guard key holds the last active sample rather
  than interpolating across a cut.

Wrong-arm controls: extending the first trajectory through the cut would
move the second camera's entry by 10.2046 scene units. Replaying a full
first-event traversal instead of the short second sweep misses the
second exit by 8.6981 units. The sample-clock quantization means the
two event **entry** eyes are very close but not bit-identical.

With the licensed submodule initialized, run from the repository root:

    python references/farbrausch/studies/theta/visual/late/gen12_camera.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k --check-all

The authoring script rebuilds both records, checks their source and
loads them through the ordinary Nodewerk editor graph, Common camera and
composition validator in a temporary **two-clip test master** with silent
clock. The extra NumPy option compares the binary32-staged interpolation
against an independent Hermite/trigonometric evaluation at all 3,005,217
displayable integer ticks. Maximum observed eye/angular deviations, in
scene units/degrees: 0.000093/0.000074 for 1816 (258 keys); 0.000061/
0.000051 for 1815 (66). The test carrier contains no Gen12 landscape, so
neither its backdrop nor footage is published as the demo. This does not
move the contiguous 352-beat master, substitute for Gen10/Event 50 history
or implement scroll, blur, particles, the terminal segment or the #139 bank.

Adapted from [Farbrausch][project]; the [attribution and CC BY-SA 3.0
terms](../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content)
apply.

[project]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k
[event]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L697-L707
