# Candytron: filtered third collapse in the 25-cut silent source assembly

From the repository root, run:

```sh
python references/farbrausch/studies/candytron/silent-prefix-global39-post/prepare.py /tmp/candy-filtered-25
```

Choose a **new directory**. In the generated `candytron.nwgraph`, cut 25 points to the [Global39 room with its original post-processing](../zusammenbruch3-post/README.md) at beats [254,264.8125), master ticks **[5,541,693,5,777,597)**. Its three diamond taps, colored subtraction and additive merge run **before** the animated white multiply from Label 9 / Spline 98. The control had no late multiply. This assembles previously reconstructed work at its actual position; it introduces no new shader or original footage, and does not restore the missing performer.

The ordinary [23/24/25-cut CAT controls](../silent-prefix/) are unchanged. Comparing the generated experiment to control 25, only `global39.nwgraph` differs among 21 files. The master, including the clip order, previous edge and zero local start, and the zero-gain/zero-velocity clock are byte-identical. An occupied output directory is refused. No shipping master or shared linker changes.

## Reproduce the two different outcomes

```sh
python tools/nodewerkc.py validate /tmp/candy-filtered-25/global39.nwgraph
python tools/nodewerkc.py compile-package /tmp/candy-filtered-25/global39.nwgraph /tmp/filtered-leaf.nwp --dxc /path/to/dxc --allow-unpinned-dxc
python tools/nodewerkc.py inspect --allow-dev /tmp/filtered-leaf.nwp
python tools/nodewerkc.py validate /tmp/candy-filtered-25/candytron.nwgraph
python tools/nodewerkc.py compile-package /tmp/candy-filtered-25/candytron.nwgraph /tmp/filtered-film.nwp --dxc /path/to/dxc --allow-unpinned-dxc
```

At the tested source (`c1d4ccbd`), the ordinary FHD **leaf** validated (19 nodes), compiled with developer DXC 1.8 dev 4662-416fab6b, and passed package inspection (29 shader roles; 171,698 bytes). Replaying the original pinned CSL through the leaf's existing checker gave RGB (60,102,140) at phase 0x8000 for its synthetic merged input; omitting the multiply left (96,160,220). This is a blend witness, not a frame capture.

The **whole prefix** failed ordinary validation and compilation with `mixed RPT7 source catalog: complete prospective source reservation exceeds 16 MiB`. No whole-film package was produced. Unmodified control 25 also returned that refusal. Do not equate an editable timeline or successful leaf package with a playable film, new accepted coverage, UHD, CI, or testing on a physical GPU.

Original authoring data: [Farbrausch, Candytron final 1.01](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2458-L2507), [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE). No original assets or source files are copied by this assembly.
