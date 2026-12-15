# Retained subdivided shell and ordered Dots

Refs #112. The production reconstruction remains in progress.

## Accepted scope and implementation status

The [Stage B High design](https://github.com/Bateriusz/nodewerk/issues/112#issuecomment-7707221667)
defines a reusable source-derived subdivided cube shell and an ordered integer
Dots image producer. Its independent design dispositions are
[Astra](https://github.com/Bateriusz/nodewerk/issues/112#issuecomment-7707453343)
and [Sol](https://github.com/Bateriusz/nodewerk/issues/112#issuecomment-7707373304).
The [coordinator implementation decision](https://github.com/Bateriusz/nodewerk/issues/112#issuecomment-7707918256)
releases this work after the source-window engine integration. The bounded
foreground adoption in #271 is a separate source-only increment.

The engine increment registers `nw.mesh.subdivided_shell@1.0.0`,
`nw.texture.channels15@3.0.0` and `nw.render.retained_passes@14.0.0` through the
ordinary Python/native catalogs and Studio graph path. Source14 lowers to RDLA
version 10. Python and C++ package ownership bind the typed recipes, exact roots,
uploads, scratch-buffer parity and ordered INIT dispatches. Runtime upload and
state selection use the existing player path; both source-free reader inventories
include the new wire decoders.

Native rendering is still unqualified. The actual Grid source14 graph adoption
will follow engine qualification in the same PR, preserving its moving camera,
foreground, other children and score. This increment is not a final review
candidate or a full-cue fidelity claim. The later post-processing stage remains
outside Stage B.

## Canonical recipes

RSH1 is an inward six-chart subdivided unit cube with one to three subdivision
levels. It preserves physical position/UV aliases and the ordered half-edge
accumulations; incidence First groups never replace the physical vertices.
The primitive seed is 24 binary32 position/UV tuples. It has no host-library
trigonometry dependency and accepts no final vertex stream.

| Levels | Physical aliases | Incidence groups | Triangles | Packet bytes |
| --- | ---: | ---: | ---: | ---: |
| 1 | 54 | 26 | 48 | 10,848 |
| 2 | 150 | 98 | 192 | 40,832 |
| 3 | 486 | 386 | 768 | 138,784 |

The 16-word header owns the table and geometry ordinal, level, material, fixed
source pass, UV/inversion flags, two ordered scale words and canonical section
offsets. Each level has an eight-word directory row. Each position or UV stencil
has 24 words: kind, reference count, up to 21 ordered preceding-level alias
references, zero fill and a final reserved zero. The final quad list is after
the source inversion order `[1, 0, 3, 2]`; emission will use fans 012 and 023.
Readers validate the small control domain before regenerating and comparing
the entire bounded canonical topology. The packet cap is 160 KiB.

Scale one is exactly a positive power of two from 1 through 512. Scale two is
finite and within 1 through 64 before binary32 quantization. Scaling is two
separate rounded operations. Source ingress additionally checks a scene-specific
outward geometry/camera and analytic depth envelope. It uses exact rational
triangle support planes and outward bounds on the existing binary32 Euler
polynomial. It preserves physical seam gaps and makes no watertightness claim.
The source admission reserve is distinct from fixed-function reciprocal-W,
interpolation and D32 behavior, which remain native qualification obligations.
A valid recipe alone does not establish that it safely encloses a scene.

RDI1 is exactly 64 bytes. Its header owns the retained table and image ordinal;
its controls are a square power-of-two extent from 2 through 1024, density
0 through 65536, seed 0 through 255 and three explicit RGBA8 colors. The write
count is `max(1, width * height * density // 4096)` and must not exceed 1024.
C++ computes the product in 64 bits before the count gate. The packet includes
the checked derived count and four reserved zero words. It contains neither a
bitmap nor an address stream.

One clear dispatch initializes the wide 15-bit plane. One thread then performs
all random writes in order, drawing the fade before the address and retaining
the last write on a collision. Fade64 truncates each high product separately.
The existing wide store and mip arithmetic follow that scatter. This necessary
serialization is bounded by the write count; clear/store/mip work remains data
parallel, and mip levels depend on the preceding complete level.

## Compatibility, qualification and cost

The consumer is retained source version 14, RDLA version 10. Its image
directory producer-kind word is explicit; existing v8/v9 branch-count meanings
remain unchanged. The implementation binds recipes to their
owner, ordinal, resource, exact INIT chain, root and shader role, including
ping-pong parity and source/compiler fingerprints. A structurally valid recipe
is only one part of that contract. Older producer and consumer combinations
retain their current allowlists and emitted bytes.

The neutral unit predicates cover all three topology levels, complete canonical
wire lengths, ordered references and fans, reserved/offset mutations, integer
and scale domains, the wide count product, and a small collision whose separately
truncated fade differs from a fused product. They use the existing complete
portable collection and routing. No CI workflow or special production oracle
is added. The original source trace is separate private reproduction evidence.

The initial local run passed 30 neutral tests in 0.13 seconds. Source reception
also matched all 1,380 frozen ordered stencil rows, all 3,450 level position/UV
words and all 768 final triangles. One small isolated C++ reader for the two
recipe headers accepted the three canonical Python shell packets and neutral
Dots packet and rejected 60 malformed packets. This 64-case reception took
1.84 seconds including a 1.67-second compile; it did not exercise an NWP package
reader or GPU. Its first private negative generator incorrectly treated the
valid owner `0xffffffff` as invalid. The preserved stop was resolved by testing
owner zero; the decoder was unchanged. Existing source/tool artifacts were
reused. No device, runtime export,
native dispatch or physical session was requested by this increment.

The engine intake passed 77 focused predicates in 7.32 seconds using one
source-bound NW02 helper and one source-bound public C++ package reader. It
covered the three depths, 21 resealed packet/ownership/execution mutations,
native source exclusions, Studio edit/save/undo, linked A/B/A ownership, both
extracted source-free reader inventories and the existing shared deformed-owner
controls. These packages contain synthetic shader containers for grammar checks.
All 19 new or changed actual shader roles separately compiled with the preserved
DXC toolchain. The first emit compile rejected a reserved HLSL identifier; the
corrected kernel alone was recompiled. That failure remains in the evidence.

The independent translation units in each private shared build used two bounded
workers and a dependent link. A private NW02 build initially added a warning
policy that the existing helper does not use; four pre-existing shadow warnings
stopped that build. The correction restored the stock helper warning policy,
reused its successful unchanged CLI object and rebuilt only the failed graph
unit. Neither engine code nor shipping warnings were weakened to resolve it.
Reader requests reused immutable binaries only after their source and binary
hashes matched. Runtime work remains serial only where dispatch output, ordered
scatter, mip dependencies or device-session isolation require it.

Remaining qualification includes frozen-feature admission, legacy byte
compatibility, shared complete source/HLSL/recipe replay, complete source exports
at FHD/QHD/UHD and a separately reviewed minimal native plan for the new runtime
boundaries. Independent receiving arms remain independent. Native dispatch and
final integration retain their reviewed gates; no full-cue fidelity or physical
claim follows from structural and shader compilation checks.
