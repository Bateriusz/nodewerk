# Procedural surface coverage and edge color

In an ordinary `nw13.scene` material, optional `surface_mask` is a
binary coverage window on **existing solid surfaces**, plus a color band.
It is not a volume, a postprocess, an alpha-blending/depth-sorting shortcut,
or a replacement geometry field. The initial lowering requires
`production-v1`; historical proof profiles and sprite materials reject it
instead of ignoring authored effects. Existing unmasked materials retain
their normal ray-march and material path.

Example normal authored scene data:

```json
{
  "sources": [
    {
      "center": [0, 0, 1],
      "core": 0.125,
      "strength": 1,
      "motion": {
        "amplitude": [0, 0, 4],
        "period_ticks": 48000,
        "phase_turns": 0
      }
    }
  ],
  "mode": "linear",
  "scale": 1,
  "bias": 0,
  "window": [0.8, 1],
  "edge_width": 0.035,
  "edge_tint": [0.1, 0.2, 1]
}
```

Source terms use signed strength and a radially attenuating influence,
clamped inside a nonzero core. The finite sum is scaled and biased, then
kept linear, wrapped to a fractional repeated band, or remapped to a sine.
Each optional center motion is sinusoidal in integer **action** ticks at
48 kHz, so segment freeze/reversal changes coverage consistently with the
objects, not the presentation clock. The closed ordered window accepts
surfaces. Near either endpoint, the edge blends the base color towards its
tint in linear color; zero width disables the tint. A material mask does
not add geometry, emit light, or change the packed scene ABI. Values
outside the finite float32 numerical envelope and windows that collapse
after float32 rounding are rejected. Work admission charges the capacity
for a mask evaluation at every possible ray step and the accepted hit's
tint; it does not depend on assumed visible sparsity.

The CPU coverage reference rounds the distance, accumulated potential and
scale-plus-bias before periodic remapping, at the same binary32 boundaries
as the shader's precise operations. This is important for wrapping: at a
bias of 524288, a contribution of 1/64 rounds away before taking the
fractional part instead of admitting a different surface in Studio. Both
signs of subnormal values are canonicalized to zero before periodic math (both when
authored and when produced by operations), matching the Common shader's
supported flush-to-zero behavior; a subnormal negative bias cannot wrap
to one. Both periodic modes explicitly subtract `floor(value)` instead of
relying on a compiler’s `frac` intrinsic for negative normal values.
CPU/GPU acceptance is still numerical, not a byte-identical result across
different math libraries, ray intersection and shading implementations.

The normal Common/DXR traces share the same mask/coverage decisions for
primary, reflection and shadow queries. A rejected surface does not stop
the ray: it skips the contiguous hit epsilon band (rather than accepting an
artificial second point on the same surface), and can find a later surface
in the same object or another object within the original ray-step budget.
The existing candidate bounds and exact distance/authored-ID rule remain.
If the near-band increment would round back to the same positive float32
distance, use the immediate representable successor as one step, not more
iterations, and reapply the original leaf and exclusive world-ray bounds.
The independent CPU reference traverses the same semantic controls.
NW-17 guide generation marks a newly revealed surface as prefer-current
when the mapped previous point failed that material's previous action-time
coverage; this is a guarded input to reconstruction, not measured SDK output.

To change an edge, color or phase, edit the normal scene JSON in the film
graph or its source document and regenerate with the ordinary importer.
The proof fixture changes coverage with time, follows a ray through a
clipped nearer surface to a farther accepted surface, and checks other-object
and color behavior. Its ordinary compile/export shader and Guide/DXR
lowerings are covered. Real hosted Windows playback, reconstruction and
artistic sphere/cell appearance remain separate evidence.
