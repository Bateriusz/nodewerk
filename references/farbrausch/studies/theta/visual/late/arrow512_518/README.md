# Theta final: standalone Gen12 Arrow, beats [512,518)

In the generated project, open `gen12-arrow-512-518.nwgraph` with its peers
beside it. This joins 15 existing, byte-pinned, editable Arrow scenes into
one composition. It keeps the original camera, 178 Arrow placements per
clip and source point-light changes. The interval is **[10,685,218,
10,810,435)** at 48 kHz, or **125,217 samples**. Do not remove the last
one-sample low palette at beats 513, 514 or 516; beats 512, 515 and 517
have no such low-palette tail. There is no soundtrack.

## Reproduce

From the repository root at #414 `ebae11057654b729db84383bb009195305b78e55`
plus this recipe, set `source` to the [pinned original Theta final
project](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k).
Use freshly named folders, or reuse previously made exact child folders in
the final command instead of regenerating them. The first three commands
have independent outputs and can run in parallel.

```sh
late=references/farbrausch/studies/theta/visual/late
python -B "$late/gen12_arrow_sequence.py" "$source" ./arrow-prefix
python -B "$late/arrow515/gen12_arrow515.py" "$PWD" "$source" ./arrow-515
python -B "$late/arrow516/gen12_arrow516.py" "$PWD" "$source" ./arrow-516
python -B "$late/arrow512_518/join_arrow.py" "$source" ./arrow-prefix ./arrow-515 ./arrow-516 ./arrow-six-beats
python -B tools/nodewerkc.py validate ./arrow-six-beats/gen12-arrow-512-518.nwgraph
```

Beat 517 comes from its existing committed study, not its generator. The
ordinary composition reader accepts only plain same-folder filenames and
does not allow nested compositions or symlinks. Consequently, the
standalone output contains the exact required scene leaves as ordinary peer
files; none needs to be duplicated in version control.

The recipe verifies stock validation, all clip endpoints and the exact
authored lamp palette at **every sample**. At the two endpoints of each
clip it compares all 178 editable placements with the absolute source pose
evaluator. The three one-sample tails are distinguished from the wrong
high palette that would appear if the preceding clip were extended.
Shader source lowering is exercised separately at FHD, QHD and UHD.

This is only the Arrow layer of source event 47 (viewport 1815), not the
full Gen12 shot. No FrameColor, FlashOut or added master coverage. The
source-lowering check does not compile DXIL, validate a GPU package or
prove native playback.

Adapted from **Farbrausch, fr-038: theta, final 1.01**. The source-derived
visually adapted files are [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
The original project and original music are not included.
