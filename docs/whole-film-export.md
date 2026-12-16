# Build an editable procedural film as one Windows player

A saved Studio composition contains an ordered clip lane, optional titles and
an exact procedural score. Its source project includes its referenced peer
scene, geometry, production and score/control files. Keep those files with
the graph when editing/building. None is needed beside the shipped EXE.

Use the repository's Windows x64 release developer environment (Python 3.12,
MSVC/Windows SDK, pinned DXC, CMake and Ninja; see the [toolchain
contract](architecture/0003-language-and-toolchain-selection.md) and
`tools/nw01/bootstrap-windows.ps1`). From the repository root in that shell:

```powershell
python tools/nodewerkc.py validate fixtures/whole_film/signal.nwgraph
python tools/nodewerkc.py export fixtures/whole_film/signal.nwgraph out/signal.exe --dxc (Get-Command dxc.exe -ErrorAction Stop).Source
if ($LASTEXITCODE) { throw 'Whole-film export failed' }
& .\out\signal.exe --verify-assets
& .\out\signal.exe --verify-transport
& .\out\signal.exe
```

Replace the example graph and output names to build a different production.
The window title is the authored graph filename without its extension,
independent of how the delivered EXE is renamed. The receipt records the title,
selected render extent, ordered cue labels and local/global cuts, procedural
score hash, score and presentation endpoints. By default the native canvas is
1920×1080; optional `--render-profile` values use the existing Common
compiler's admission rules. There is no demo-specific command, template EXE
or post-link media injection. The runtime keeps the Common D3D12 capability
requirements; this path does not require exclusive RTX 50-series features.

The compiler first emits the entire graph and offline DXIL into **one** NWP.
It invokes the checked `nw07-release` CMake preset and links the normal Win32
D3D12/WASAPI transport. It compares PE RCDATA/100 against the exported NWP
byte for byte, decodes the release package and checks native asset verification
before replacing the requested EXE. The accompanying `out/signal.export`
directory contains `film.nwp`, generated linkage inputs and `composition.json`
with the package, score and EXE SHA-256. Ship **only the EXE**. Original
reference audio, rendered media and private workstation paths are not
runtime dependencies. `--film-build-dir <separate-directory>` reuses compiler
objects across subsequent builds; use one writer per build directory and keep
that directory separate from the graph and outputs. A bad `--report` path or
failed replacement leaves the prior published files intact on a normal writable
filesystem. Use `composition.json` in the companion directory or a separate
path for the receipt.

The ordinary whole-film path chooses each geometry BVH split axis and median
from the same binary32 swept bounds it writes into the native scene table.
Equal axis spreads keep X/Y/Z order; equal sort keys keep authored object ID.
Zero is normalized before comparisons, and existing outward padding and
median balance are retained. The Linux delivery verifier independently
re-lowers the exact editable scene and still compares every emitted byte.
A wrong geometry, bounds value, or noncanonical tree does not qualify.
The historically qualified reference and direct single-scene compilation
keep their existing topology and package identities.

`--verify-assets` is a no-device check of the actual embedded release package,
its authenticated digest, frame program, title atlas, score and endpoints.
`--verify-transport` additionally exercises the real cursor across both ends
of every segment, seeks/renders procedural PCM and checks natural completion
on controlled sample ticks; it does **not** claim a displayed frame or
physical audio. For physical verification run the EXE with no arguments on
the target Windows system. Check for natural completion, all authored cues,
zero audio underruns/clock discontinuities and exit 0. For native captures,
`--verify-native <empty-output-directory>` checks the display actually fits
the compiled profile and writes a lossless midpoint frame for each segment.
On Linux, ordinary export to `.nwp` is supported with DXC and the native
graph identity helper. Linking/executing a Windows EXE is not.

Ordinary whole-film exports use a portable offline policy for BVH partitions
and cached inverses of isolated world-static frames. The inverse is derived
from the authored position, Euler angles and scale, with exact degree
reduction and fixed arithmetic instead of host trigonometry and matrix
elimination. Static ancestry contracts before the final binary32 conversion,
so structural zero-roll coefficients stay zero without erasing real small
angles or nested translations that cancel. The immutable swept leaf encloses
the delivered cached block.

An object with any animated ancestor, or any static parent shared with an
animated chain, retains the pre-existing source-swept leaf and cached
transform policy. The player, animated interpolation and authored scene
and resource admission limits are unchanged. The Windows producer and
independent Linux verifier still compare every scene-table byte; there is no
fallback that accepts a mismatch. Existing qualified archives remain bound
to their original source, and legacy direct/reference outputs retain their
historical numeric policy.

Standard `.exe` export always uses the stock neutral player, including after
editing the reference graph. The pre-existing [The Cube acceptance route](nw20/playback.md) retains its
historical resource names, exact qualified compiler profiles, dedicated
caption/cut/assets tests and optional DXR experiments; those are not
requirements for an independently authored film. The [CI
proof](ci/whole-film-proof.md) uses an original, independent two-cut project.

## Global display Glare

An ordinary composition may author one optional `glare` JSON parameter
on `nw.film.compose@2.0.0`. Version 1.0.0 keeps its original empty parameter
schema and canonical identity; it rejects `glare`. Graphs select version 2
explicitly and Studio never upgrades a version-1 node on edit. The closed
version-1 effect recipe contains `version`, positive
integer `owner`, `pass:31`, `flags:0`, a nonempty half-open global-tick
`interval`, integer `threshold` in 0..254, three RGB tint bytes, two ordered
binary32 `radii` in 2^-16..0.125, two `gains` in 0..4, and `smooth` in 0..1.
Reject extra/duplicate members, nonfinite values, nonzero subnormal controls
and an interval with no primary-film intersection. The owner identifies the
authored effect; each cue continues to use its own local camera/action clock.
An interval must intersect an SDF cue and must exclude all retained and raster
cues. The fixed reference and private observer keep their original program.
Omitting the parameter keeps the prior program exactly, while
a version-2 graph retains its distinct source identity. The operator version,
effect recipe version and NWP package minor version are separate contracts.

One eight-stage shader bank runs after the ordinary child display result and
before titles in every intersecting cue. Each stage checks the same global
tick, so partial-cue endpoints, seeks and re-entry do not reset the effect.
The immutable display grab uses packed RGBA8 and the two intermediate ranges
are always 512×256. All ranges reuse the already declared prepared UAV after
explicit ordering of the child's output and workspace. The required maximum
is the larger of the existing scene workspace and `4*width*height+1,048,576`
bytes, with the existing 64 MiB ceiling. There is one 60-byte immutable recipe
and no separate per-cue allocation. A silent coda keeps the ordinary title path.

The stages are grab, downsample, threshold, X0, Y0, X1, Y1 and composite.
The centre-sampled, centred 2:1 active rectangle is resampled into 512×256
using a clamped bilinear 3×3 `(5,6,5)/16` kernel at source-pixel offsets
−1.2/0/+1.2. Threshold subtracts the selected gray byte and divides the RGB
sum by `3*(1-threshold/255)`. Each X/Y pair uses the nine ordered weights
`(1,2,3,4,5,4,3,2,1)/25`; its selected normalized radius scales by 512 in X
and by `2*256` in Y. Only Y applies that round's gain. Every intermediate
store clamps and converts half-up to UNORM8. The final bilinear glow is
multiplied by RGB tint and combined with the preserved display as
`glow + original - smooth*glow*original`, followed by the same UNORM8 store.
Letterbox pixels are unchanged by this post. This current numeric contract
does not assert historical PS2 partial-precision, sampler or framebuffer parity.

The bounded dispatch counts are `2*width*height+6*512*256` invocations before
thread-group padding; downsample and four blur stages take at most
`45*512*256` bilinear samples, and the final pass takes one per active-rectangle
pixel. Stages remain ordered because each reads its predecessor's stored
bytes. Ordinary source/package verification receives the complete shader
inventory, resource layout, barriers, global clock and stage order. The
point-light/fracture role receivers keep their separate scene-only claims.
