# NW-43: Theta editable source study

This draft authors the first 288 source beats (125.217 s) on a single 48 kHz
clock. Open `theta.nwgraph` in Nodewerk Studio, with the ten editable
Common scene graphs and JSON peers beside it. The soundtrack is an original
procedural timing-marker sequence, not a reconstruction of the music.

The saved `wormhole.nwgraph` supplies samples 333914 through 959999. It
generates two displaced 255-cell face-grid bands, bends and centers the
actual pair, draws 26 affine instances, then draws a separate flash grid.
Source material and camera timing use the same sampled clock. The output
adds the masked Theta layer before subtracting the FR layer, with RGB
saturation at each step. The masks use fresh editable rectangle shapes.
The wormhole continues through original event 39 (beats 38–46), after the
last title has faded at beat 40. At beat 46 the master resumes Generation 11
at its original local sample 960000, under the white hold. The opening
overlay and cross-cut flash timing are unchanged. The cross-cut rises over
beats 42–46, holds to 48 and falls to 52; its scalar white smoothstep is
not the original per-channel linear Screen ramp.

The height lookup uses periodic wide-truncated Q16 coordinates. The original
signed overflow result at large coordinates remains unknown. The source
mapping and other open reference-fidelity items are in `timeline.json`.

## Generation 2: the six static boxes

At beats [48,64), open `counterorbit.nwgraph` and inspect `gen2_unit_box` and
the six `outer_0` through `outer_5` objects. These replace just the six outer
torus proxies. The source unit cube has its origin at the bottom (op 81,
flag 4), so its center is at Y = 0.5. Op 570 moves it +4.625 along X. Op 577
emits the first copy at zero rotation, then advances the Y rotation
for the next copy. Its saved step is binary32 `0x3e29fbe7` turns, **not** an
exact sixth of a turn. For copy index i = 0…5, let a = 2π × i × that step (radians). Each center is
`(4.625 cos(a), 0.5, -4.625 sin(a))`, with the box itself rotated by `a`.
The boxes have no parent or animation in this checkpoint. The other scene
objects, editable camera, substitute materials, cuts, flash and marker score
remain as before. This is not the original animated or textured scene.

## Attribution and license for this sample and its packaged content

**Original: fr-038: theta**, final version 1.01, Farbrausch, released at
the Ultimate Meeting 2004. paniq: concept, music, graphics, design and
direction; cp: additional graphics and design; ryg: main code and additional
tweaking; chaos: code; fiver2 and gizmo: werkkzeug3 co-development.
The [original credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/readme.txt)
also credit kb and yoda for namedropping.

The upstream [project files and music](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta)
carry this [license notice](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/LICENSE):
[Creative Commons Attribution–ShareAlike 3.0 Unported](https://creativecommons.org/licenses/by-sa/3.0/).
The source-derived Theta graphs and reconstructed audiovisual content, including
that content in a generated package or player, are adaptations distributed
under the same license. Keep this attribution, identify downstream changes,
and distribute adaptations under the applicable ShareAlike terms. The
authors of the original have not endorsed this reconstruction.

Nodewerk reconstructs a partial timeline with editable procedural operators,
including replacement masks, substitute scene materials, and a new timing
score rather than the original soundtrack. No original recording, photograph,
font or stored mask is included. The independently developed Nodewerk engine,
Studio, compiler and player **software** retain [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0);
that software license does not relicense the adapted demo content. The
sample README is included with the editable sources in the standard package.

## Build the authored graph

From the repository root with the documented pinned Nodewerk toolchain:

```sh
python tools/nodewerkc.py validate samples/theta/theta.nwgraph
python tools/nodewerkc.py compile-package samples/theta/theta.nwgraph theta.nwp --dxc "$DXC"
```

With the normal Windows release build toolchain, the same source can be
submitted to the ordinary standalone export command:

```powershell
python tools/nodewerkc.py export samples/theta/theta.nwgraph theta.exe --dxc (Get-Command dxc.exe -ErrorAction Stop).Source
```

## Editable film CI delivery

This draft opts into the existing [version 2 editable film delivery contract](../../docs/ci/editable-release-samples.md)
with [`delivery.json`](delivery.json). It declares the exact master, ten
child graphs, one master title asset, local procedural marker score, manual tools
and nonruntime timeline evidence. The score SHA-256 is the compiled NWAS
digest, not the JSON file hash. Update the manifest and master score digest
alongside any score or peer change; the connected visual end must equal the
score duration with no silent coda.

The existing planner, `windows-release-samples` and independent `ci-verdict`
own qualification. After successful exact-source CI, the expected named
archive is `theta-fhd.zip`, with one standalone FHD EXE and editable sources.
Enrollment alone does not establish a successful build, native playback,
physical RTX performance, soundtrack or original reference fidelity, final
production acceptance, or merge readiness. No shared workflow is changed.

## Repeatable source-clock checks

Run the sample-owned manual witness from the repository root:

```sh
python -B samples/theta/verify_source.py --negative-controls
```

It uses the ordinary Nodewerk parser/composer, including actual procedural
score compilation, and compares its admitted clip order, exact half-open beat
windows, title order and placement intervals, score hash and observed source
peers against the independent authoring ledger. The report separates the
authored prefix from the full reference timeline. Negative controls mutate
in-memory admitted records (one-tick clip/title drift, stale score identity,
missing peer, reordered clips, the old beat-40 cut and a reset return clock); they check the witness, not the compiler.
They do not change the saved graphs or authoring ledger.

On Windows the optional sample helper runs the same check, then invokes the
ordinary standalone export. Use an output path outside the source project:

```powershell
powershell -NoProfile -File samples/theta/build.ps1 -Output C:\Temp\theta-study.exe
```

For relocated editable sources, pass `--nodewerk-root` to the Python witness
or `-NodewerkRoot` to the PowerShell helper, pointing at a compatible checkout.
Use the normal pinned toolchain; the helper does not install or substitute
tools. These are sample-owned manual authoring helpers, not CI entry points
or new required checks. They do not replace the manifest or independent ZIP verification,
and do not qualify native playback, hardware performance, or original
reference fidelity.

## Source and coverage

[Issue #112](https://github.com/Bateriusz/nodewerk/issues/112) and
[`timeline.json`](timeline.json) record the source graph identity and portions
authored, approximated and still absent. The camera, presentation and audio
share the source beat mapping; ordinary authored substitutes do not claim
reference pixel, engine-semantic or soundtrack fidelity. Neither source music
nor the photograph, original fonts, meshes, code, captures, compiled NWP or
executables are included. The generation8 roads, two independent moving streams, and camera are an
authored stock scene. Its separate photographic landmark is intentionally
unfilled. No alternate landmark, faithful source particles, or original
Gen8 entry/exit color effects are part of this stop. A wider rights/visual
decision, original title glyph fidelity, the distinct scene-material targets and later retained surface, and
remaining beats all stay open.
