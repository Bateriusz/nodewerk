# Private compound packed15 source-order proof

Scoped High design coordinator PROCEED #414 comment 8016325859. This
study-local CPU witness exercises the actual source operands established in
[canal_tetra](../canal_tetra/README.md). It is **not** a new operator,
registered recipe, native/GPU implementation, historic image or final
rendered texture. It writes no image bytes; the tracked JSON receipt
contains only hashes, scalar controls, order and logical reservations.
Historical seed/cadence, Film@2 R3 full typed master and actual source
material admission remain on HOLD.

## Exact bounded order

The three 1024² original brush programs are distinct. Both first and
second white stripes use their actual independent affine coordinates;
the third actual wrap1 brush has two wrap centers and no affine. The
private plan is a fixed source-owner sequence (not arbitrary image DAG):

1. Glow branch0 overwrites A, then its actual affine A→B **initializes** B.
2. Glow branch1 overwrites A; saturated source affine-add into B.
3. Wrapped Glow branch2 overwrites A; direct saturated pixel-add into B.
4. Store the **combined** B once into the output and A, then ten packed15
   mip stages alternate the distinct banks to the one destination.

No existing RPI1 recipe can represent these three distinct source glows
while preserving the accumulator; this is a private proof of order only.
No tint/black clear/Seed stage is substituted for the first actual
transformed branch. Two executions initialize B with different stale
values (13, 32767); both return exactly the same complete output because
actual first branch overwrites B. Order is an explicit checked trace even
though addition itself is commutative. Swapped branch order, omitted
branch/store, swapped mip, incorrect first Seed, wrong branch, bank alias,
wrong extent, output alias and wrong destination extent are rejected.
There are no claimed actual fences or device barriers in Python; stage
identity and execution are sequential. A real shared/native path and its
actual barriers, binding and failure handling would need separate review.

Two distinct 1024²×8 B arrays each have 8,388,608 logical bytes. One RGBA8
mip-chain destination has 5,592,404 bytes; isolated logical sum is
22,369,620 bytes. The exact 17-stage source probe has seven full-size
stages plus ten mip stages, 7,689,557 pixel operations. This is a declared
CPU witness work/bank accounting, **not** actual runtime resource custody,
CPU allocation peak, GPU memory or the full master pre-emission-budget
proof. In particular the independent reference deliberately materializes
all three full intermediate branches, and NumPy creates temporary arrays;
that is not the proposed logical serial work schedule.

## Complete independent all-lane controls

One path executes the source-order CPU two-bank plan row-by-row. An
independent reference computes source stripe colors using explicit scalar
packed15 GammaCode and source interpolation, materializes three separate
branches, combines them before quantization and mip, then compares every
packed15 branch and every packed15 mip hash plus **every** RGBA8 byte
across 1,398,101 texels. All four lanes are separately computed. The three pre-affine Glow strand alpha ranges are 32764–32767; the actual
post-affine branch alpha ranges are respectively 32764–32767, 32763–32767,
and 32764–32767, independently matched against the materialized reference.
Actual post-affine branch1 pixel (581,0) is RGBA15 (3876,3876,3876,32763).
Alpha is not copied from RGB or forcibly filled as opaque. Final alpha is
255 because the actual source branches saturate it. Both poisoned-bank
executions also match all packed15 branch and mip hashes before quantization. Source no-output scalar controls include:

| Actual source coordinate | Three RGB15 operands | Combined RGB8 |
| --- | --- | --- |
| (376,8) | 834,0,0 | 6 |
| (576,8) | 0,2084,0 | 16 |
| (0,0) | 0,0,32766 | 255 |
| (372,1) | 1084,0,32128 | 255 (saturation) |
| (374,4) | 2798,0,22562 | 198 (incorrect branch quantize/add gives197) |

At actual source 2×2 block (648,0), merge at packed15 first and then mip
returns 254, versus 255 for the wrong per-branch mip-then-merge order. The
complete output hash is of CPU proof bytes only, not a historical D3D9
record or a generated player asset. CPU scalar and vector evaluation
specialize to exact source .5-power, full-alpha stripes and actual source
finite affines; this is not a general Glow or arbitrary-source evaluator.
No assumption about unknown prior-frame contents or soundtrack.

From the repository root, with the original licensed visual project
locally available and NumPy installed:

```sh
PYTHONPATH=tools python -O references/farbrausch/studies/theta/visual/gen10/compound_proof/packed15_order.py ORIGINAL.k
```

The pinned original source is re-extracted by the preceding extractor,
individual RPI1 recipe and source merge refusal checks run, then the full
private CPU proof compares the checked-in canonical receipt. Optional
`--write NEW.json` writes a new receipt only; it never overwrites. No
operator registration, shared source, master, shipping, time, CI or
native/RTX qualification follows. See the [Theta attribution and license](../../../../../../../samples/theta/README.md).
