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

The first implementation increment provides canonical Python recipe encoding,
bounded C++ recipe decoding, source-order subdivision and integer scatter shader
generation. The new operators and RDLA packet family are not registered by this
increment. Ordinary graph lowering, full package ownership, runtime bindings,
source-free SDK inventories and Studio/catalog integration remain implementation
work. This foundation is not a render qualification or a final review candidate.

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
separate rounded operations. Source ingress will additionally require a
scene-specific outward camera/geometry/depth certificate; a valid recipe alone
does not establish that it safely encloses a particular scene.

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

The intended consumer is retained source version 14, RDLA version 10. Its image
directory producer-kind word is explicit; existing v8/v9 branch-count meanings
must remain unchanged. The full implementation must bind recipes to their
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

Remaining qualification includes both ordinary source-free package readers,
negative ownership and adjacent consumers, shared source/HLSL/recipe replay,
complete source exports at FHD/QHD/UHD, and a separately reviewed minimal native
plan for new runtime boundaries. Common tool setup and reader builds will be
shared when their exact source identities match. Independent receiving arms
remain independent. Native dispatch, source adoption and final integration
retain their separate reviewed gates; no full-cue fidelity or physical claim
follows from these recipe-unit checks.
