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

For ordinary whole-film exports, scene packing uses a portable offline
numeric policy for BVH partitions and cached local TRS inverses. The inverse
is derived using the admitted authored position, Euler angles and scale,
with exact degree range reduction and fixed arithmetic rather than host
trigonometry and matrix elimination. The engine preserves author precision
through static ancestor contraction and converts only the final cached
matrix to binary32. Exact zero-roll coefficients stay zero without erasing
real small rotations or large nested offsets that cancel in the final world
pose. The swept BVH encloses the same delivered affine block and uses the
same parent jump as the player. Mixed hierarchies sweep the actual packed
animated controls and their shader interpolation. For animated steps the
componentwise bound separates rotation uncertainty from scale and charges
offset rounding at the same origin as the shader. Composition roundoff
propagates through the axes that actually interact. Anisotropy alone does
not inflate an unrelated axis or increase the authored work allowance.
Signed unit-scale translation chains keep exact post-cancellation bounds. The shader's dynamic-track
evaluation itself is unchanged. Closed authored-scene declarations remain
validated in the source domain; a slightly different decoded extent is
included by the runtime BVH without allowing an invalid authored bound.
The Windows producer and independent Linux verifier still compare every
scene-table byte. Existing qualified archives remain
bound to their original source; legacy direct or reference exports keep their
historical numeric policy.

Standard `.exe` export always uses the stock neutral player, including after
editing the reference graph. The pre-existing [The Cube acceptance route](nw20/playback.md) retains its
historical resource names, exact qualified compiler profiles, dedicated
caption/cut/assets tests and optional DXR experiments; those are not
requirements for an independently authored film. The [CI
proof](ci/whole-film-proof.md) uses an original, independent two-cut project.
