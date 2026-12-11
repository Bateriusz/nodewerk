# Colored procedural 15-bit images

`nw.texture.channels15@2.0.0` adds an authored RGBA8 base and an RGBA8 target
for each ordered rectangle. It is an initialization-only logical texture
recipe. A normal `nw.residency.generate_texture` bridge supplies it to the
existing `nw.render.multipart@1.0.0` consumer. The source remains editable and
uses the ordinary graph, Studio save and package export paths.

## Explicit version and source grammar

The operator version selects the grammar. V1 keeps eight-number rectangle
rows, an opaque black base and white targets. V2 requires these root fields:
`width`, `height`, `branches`, `blur` and `transforms`. Each branch requires
`base_rgba8`, `rectangles` and `transforms`. Each rectangle requires `center`,
`radius`, `half_size`, `alpha`, `power` and `rgba8`. Both colors contain four
integer channels in RGBA order, each from 0 through 255. No color defaults or
field-based version inference apply.

For example, one rectangle on a blue-gray base can be authored as:

```json
{
  "width": 64,
  "height": 64,
  "branches": [{
    "base_rgba8": [16, 32, 48, 255],
    "rectangles": [{
      "center": [0.25, 0.25],
      "radius": [0, 0],
      "half_size": [0.24, 0.24],
      "alpha": 1,
      "power": 0.25,
      "rgba8": [224, 32, 64, 255]
    }],
    "transforms": []
  }],
  "blur": [0, 0],
  "transforms": []
}
```

The existing bounds remain: each dimension is a power of two from 2 through
1024; one or two branches; one through sixteen rectangles per branch; and
zero through four transforms at each transform stage. Two branches must fit
the existing scratch capacity and reach the same merge bank. Duplicate,
unknown, missing, nonfinite and out-of-range data fail before lowering.

## Arithmetic and compatibility

The producer expands each authored channel with `(c << 7) | (c >> 1)`.
Consequently 255 becomes 32767. Its Fade64 operation retains the two separately
truncated high products before doubling their sum. At full rectangle alpha,
white over black is 32766 and black over white is zero. This also applies to
the alpha lane; it is not floating-point interpolation.

The branch affine, saturating branch merge, blur, final affine and Store stages
keep their existing order and integer behavior. The vertical-invariance
optimization retains its geometric predicate. Work buffers, image bindings,
initialization dispatches, RPT2 tables, root convention v2 and the multipart
consumer remain unchanged. V1 uses its original producer body; tests freeze
the complete Theta v1 HLSL sequence and structural package bytes.

The multipart consumer still builds its existing mips from packed 8-bit
values. This Stage A producer extension does not alter that consumer. The
separate [Stage B static retained consumer](nw06-retained-images.md#static-mesh-and-procedural-image-consumer-v3)
retains source15 channels through mip reduction and adds lit static meshes.
The [Stage C affine consumer](nw06-retained-images.md#finite-affine-motion-for-the-source15-consumer-v5)
binds finite translation/rotation tracks to that same initialized image and
assembly. It keeps the producer, source15 mips and post-light sampler unchanged.

## Editable examples and source boundary

The registered test inputs in `fixtures/graphs/channels15/` include a neutral
four-color graph, an edit of its first target, a v1 compatibility control and
the exact selected BWSquare recipe. They are ordinary graphs with a 64 by 64
multipart consumer. The image layer displays the procedural output; the
three required mesh materials are zero RGB. These are image fixtures.

The BWSquare producer comes from the selected Flat161, ten GlowRect and
Transform284 chain in [`fr_public` at
`8c8f82c2ae01133370e649bbc05916e7aceecadd`](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd).
The frozen `source-spec.json` preserves the primary-source trace, exact 1024
by 1024 recipe and selected level-0 15-bit and packed-byte controls. Its
proposal status describes the original trace, not an execution result.

### BWSquare fixture attribution and license

`bwsquare-producer-source.nwgraph`, `bwsquare-static-source.nwgraph`,
`bwsquare-motion-source.nwgraph`, and the selected BWSquare content in
`source-spec.json`, `static-lit-spec.json` and `motion-lit-spec.json` adapt
**fr-038: theta**, final version 1.01, by **Farbrausch**.
Retain the [original credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/readme.txt),
also reproduced in the [Theta attribution](../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content).
The upstream [license notice](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/LICENSE)
and [Creative Commons Attribution–ShareAlike 3.0 Unported](https://creativecommons.org/licenses/by-sa/3.0/)
apply to this source-derived fixture, its selected specification content and
adapted content in generated packages. Nodewerk changes the selected bitmap
chain into an editable typed procedural recipe, records numerical controls,
and displays it through a neutral multipart consumer. Stage B also adapts the
static six-cube branch, its authored UV0 and source15 mips into an editable
assembly with explicit inspection camera/light and a modern max-four sampler.
Stage C adapts the selected version-13 `theta_final.k` hierarchy
Cube81 → Transform570 → Multiply577 → Transform585 → Add588 → Transform589
→ Viewport590 for beats `[48,64)`. The model rotation/translation and common
translation use the traced linear roundabout, basspound2 and poundecho curves,
including the float32 `.166` rotation step and phase resets. Its declared
rational tick adapter and local coordinate frame are modern Nodewerk
contracts. The selected camera590 endpoint curve is retained; two light rows
are explicitly inspection settings. The remaining Add588 branches, original
complete light execution, transitions and full 609-beat film remain outside
this adaptation. The complete bounded source trace and R2 motion design are
bound by [support #193](https://github.com/Bateriusz/nodewerk/issues/193).
The original authors
have not endorsed this adaptation. The independently authored neutral/control
fixtures and Nodewerk engine software retain their repository licenses.

See [support issue #180](https://github.com/Bateriusz/nodewerk/issues/180) for
the accepted Stage A scope and independent design dispositions.

Stage A's ordinary minified display uses the legacy consumer mips. Its
BWSquare parity claim covers the selected level-0 producer values. Source
material, lighting, geometry placement and full Gen2 composition remain
outside Stage A; the retained consumer documents the separate Stage B/C
scope. The [bounded native witness](ci/channels15-native.md) uses the
existing Bunt/Theta reader and the existing `windows-native-proofs` job;
portable source/export controls do not establish native pixels. Actual DXC,
Windows observations and physical acceptance retain their separate evidence.
