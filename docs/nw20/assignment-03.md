# Whole-film Nodewerk production

> Historical Assignment 03 receipt. [Assignment 05](assignment-05.md)
> supersedes the separate credit and silent coda for the active production.

Open `productions/nw20/the_cube.nwgraph` in the normal Nodewerk Studio.
The editable graph owns the 48 kHz clock, ordered clip windows and local
offsets, eight title intervals/fades, bound procedural score and silent final
credit. Clip nodes reference existing authored scene data and operator
settings as inputs, not executable scene packages. Keep the referenced files
alongside a scratch copy of the graph. They are not separate CI targets.

Export with Studio's normal **Export**, or from the repository root:

```text
python tools/nodewerkc.py export productions/nw20/the_cube.nwgraph build/cube-assets --dxc PATH_TO_PINNED_DXC
```

This produces exactly one native `the_cube.nwp` plus its resource build files
and composition receipt. There is no call to the standalone cue package
compiler and no per-cue executable build. Internally the compiler lowers
distinct shader entries and data fragments. They share one root signature,
prepared scratch buffer, one ordered command program, title atlas and NWAS.
Output from `c_pre_c` and `c_pre_d` retains the validated scalar-map/partition
SRV paths; the literal tables are not regenerated. CI builds the Cube native
player once and attaches one whole-film artifact.

The licensed title masks retain source attribution and exact bitmap samples.
The final **Remake made with Nodewerk** credit remains centered white on black;
the whole-film GPU compositor uses a deterministic built-in lettering face
instead of Windows GDI popup lettering. The Coda is separate from the
original titles and has exactly 96,000 silent samples. The accepted
procedural soundtrack is not replaced by an original recording.

The native executable loads one package/player and starts one WASAPI clock
only after successful graphics initialization. The runtime binds the active
cue's authored local tick, then applies the title/credit overlay using the
global sample before the same output is presented. A failed or occluded
presentation or an entirely missed cue cannot certify completed playback.
Run the normal executable for the continuous film; `--verify-assets` checks
the embedded schedule, raw media, and audio continuity without a GPU.
`--verify-graphics 4` or `--verify-graphics 5` exercises the specific cue
on Windows; the no-index form tests every cue's first and last frame.

**Qualification:** an offline decode and green CI establish the package and
build contracts, not actual Ada/WASAPI playback, on-screen continuity, or
optical equivalence. Use the same immutable standalone executable for the
owner's validation. Brightness comparison is deferred; the wider
time-aligned visual and audio acceptance in NW-20 #67 still applies.
