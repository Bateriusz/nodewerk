# Theta final: Gen12 Arrow, beats [517,518)

Open [study/lights.nwgraph](study/lights.nwgraph) with the three adjacent files. The two editable scene peers carry the original moving Arrow instances, camera and two lamp arrays on absolute 48 kHz samples **[10,789,566, 10,810,435)**. The source palette brightens after 3,943 samples and stays bright for the remaining 16,926. Unlike [516,517), this beat has **no one-sample low-strobe tail**. This standalone composition starts its local clock at zero; all object and camera tracks retain the original absolute phase. Its instrument and note gains are zero.

The original 178 placements and six relevant source light copies (1795/1797, copies 1–3) are selected by the existing Gen12 source emitter and camera envelope check. This is the Arrow layer of direct viewport 1815, event 47; it does not reconstruct the other original layers. CPU samples test this layer, not archived output frames.

## Reproduce

From the repository root, against a clean #414 checkout based on `a3fb0f060542e550bd61b9cd2b7ad1f6c4de7989` containing this directory:

```sh
d=references/farbrausch/studies/theta/visual/late/arrow517
python -B tools/nodewerkc.py validate "$d/study/lights.nwgraph"
python -B "$d/gen12_arrow517.py" /path/to/theta_final.k ./new-arrow517
diff -rq "$d/study" ./new-arrow517
```

The generator enumerates all 20,869 source palette samples, regenerates the editable graphs, checks the stock validator and performs FHD source lowering (seven shader roles). At six selected ticks, all 178 editable poses match the original evaluator to within 0.00026 chart units and 0.012° yaw; substituting the preceding beat moves at least one Arrow by more than 0.39 chart units at every probe. These sparse comparisons are not a full-tick pose-error bound. At FHD pixel (350,460), the modeled red channel rises from 0.263691 to 0.280051 across local ticks 3,942–3,943. Muting either lamp group reduces its contribution without changing depth.

No master changes, new linked presentation time, audio synthesis, complete Gen12 shot, source-frame equivalence, DXIL/package, Windows playback or physical acceptance claimed.

Adapted from [Farbrausch, fr-038: theta, final 1.01](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k), by Farbrausch. The source-derived geometry, camera and light adaptations are [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/); this study extracts the stated interval and adapts it to editable Nodewerk graphs. The original .k is not included.
