# Joint projected material and screen multiply control

Source-only engineering fixture for the narrow stateless, ordinary FHD Common
contract. It is not a Candytron remake, a performance benchmark, an artistic
acceptance fixture, or a claim about a DXR or optional reconstruction profile.
The tilted procedural panel, point lights and score are derived from Nodewerk's
neutral projected-material fixture. No external images, soundtrack or source
assets are required.

Open `joint-material-layers.nwgraph` in Studio; all five linked children are
ordinary editable graphs. The composition uses the same book-ended native
clock and 12,000-tick neutral score as the existing release fixtures. The cue
roles are:

| Cue | Role | Projected material | Post-tone screen multiply | Local start |
| --- | --- | --- | --- | --- |
| 0 | S, stock | off | off | 200 |
| 1 | P, projection only | on | off | 200 |
| 2 | L, multiply only | off | on | 200 |
| 3 | B, both | on | on | 200 |
| 4 | Distinct stock Prepare donor (not a matched arm) | off | off | 200 |
| 5 | B, the same linked child re-entered | on | on | 400 |

S, P, L, B and the re-entry have the same camera keys, light timing, geometry,
ordinary NFS scene bytes and active prepared resource binding. The projected
inputs match in P/B and the layer inputs match in L/B. The donor adds a third
geometry instance using the same stock operators and exists only to supply a
genuinely different same-entry Prepare binary for the private rejection.

The RGB witness uses the stock reader's small sample grid at matched local
ticks 600 and 1,500. Covered and uncovered surface points cross the half-open
pixel boundary between x=959 and 960. Matched miss points include x=100 inside
the multiply region and x=1,600 outside at tick 600. It computes the keyed
Q16→Q8 factors independently, requires a fractional-bin margin, checks RGB
headroom before/after multiply, and compares B against the same operation on P
and L against the operation on S. The covered material difference must remain
visible after the layer; the paired background must agree. The fenced native
session includes a backward seek and re-entry; two single-render fresh reader
sessions provide corresponding whole-frame checks against both B occurrences.

The package witness binds the actual Prepare/Refit/CSMain/Compose dispatch,
cue clock, shared UAV, exact scene and empty atlas. The decoded NFS camera
keys give exactly representable matched 16-word camera/time inputs at the two
chosen ticks. This is a calculation from real consumed inputs, not a byte
readback of the private prepared UAV. Exact sealed Prepare and Refit byte
equality must follow independent reconciliation of the actual scheduled P/B
slots to trusted source. Standalone RGB capture alone is insufficient. Real
private control packages swap the donor Prepare into both S and L, or swap P
or L's genuine CSMain into B, and preserve the package wrapper and schedule.
No modified package is executed or published.

The existing Windows sample job can collect a separate headless functional
readback when this fixture is selected. Before launching the stock Studio
preview it freezes and checks the ordinary ZIP, its unique PE-embedded NWP,
and the exact shipping-source reader build. A distinct same-attempt evidence
ZIP carries the stock reader hash/build inputs, observed adapter, stock
render/readback acknowledgements, captured sample words and frame hashes.
The existing independent Linux verifier checks all ordinary ZIPs first, then
recalculates this fixture's oracle from those bound records. It never runs
the delivered reader, nor any editable or downloaded script.

For each of the 12 native FHD readbacks, the producer streams the same bytes
through SHA-256 and a complete RGBA32F sanity check. All 2,073,600 pixels
must have finite RGB and alpha exactly 1; HDR values outside [0,1] are not
rejected just for their magnitude. Only a count, digest and the 12 frozen
sample tuples travel with the receipt. The consumer verifies the exact
whole-frame **producer count** and digest comparisons, but independently
recalculates the numeric oracle **only at the sample points**. This does
not assert whole-frame image parity with a reference image.

The two stock reader shader headers have a separate authority from the joint
receipt: the [ordinary Windows release-template artifact](https://github.com/Bateriusz/nodewerk/actions/runs/47929180344/artifacts/16107704852)
from attempt 1 (outer SHA-256
`e20e19f6b8dcb0e857d5729cb3a87d73b2714f8c0628798cfe81335f873e2f7d`).
It was built without this joint test. The verifier binds its two literal file
digests to the exact shipping HLSL, the two CMake target declarations, compiler
recipe, header packer and pinned DXC distribution. The producer also checks
the actual configured DXC executable against the template's tool signature.
Neither the producer nor consumer downloads the reference artifact at run time.
If an input intentionally changes, requalify the two headers from a separately
authenticated ordinary template produced with the new inputs, not by accepting
digests printed by a failing joint specimen.

The readback does not imply a DXGI Present, scanout, speaker playback or RTX
performance. Only the exact observed Microsoft software identity is labeled
WARP. The standalone EXE is not launched by the capture verifier; it reads
and checks its embedded package before the trusted reader submits the
unmodified bytes. The ordinary artist/compiler path remains
`python tools/nodewerkc.py export` with that fixture graph and the pinned DXC.
