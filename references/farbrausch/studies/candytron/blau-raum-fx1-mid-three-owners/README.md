# Global42: source midpoint with all three original visual owners

Open [mid-three-owners.nwgraph](mid-three-owners.nwgraph) in the ordinary graph reader/Studio. It is the exact source midpoint at output tick **5,943,276**, phase 32768, of the [264.8125,280) callback. The prior [entry study](../blau-raum-fx1-entry-three-owners/) supplies the source-authentic static key39 actor and seeded extruded solid with the maintained room. This increment applies the original Label39/Spline107 rotation and Spline108 translation to all three owners, the two local point lights inherit that same common transform, and both terminal color layers are evaluated at the actual source phase before cropping. The camera remains the original fixed view.

The original Spline108 contains a tangent guard at phase 68,608, outside the stock runtime curve-key domain. Keep it when deriving the authoring-time first-segment tangent: the midpoint parent translation in signed Q16 is (35680,61570,-44481), not (28544,61570,-35584) as when that guard is discarded. Midpoint rotation is (0,-119091,0). This is a fixed sampled authoring result; no runtime curve domain is extended and no normalized guard or dense sampled approximation is installed.

Stock CLI accepts 31 nodes. FHD structural lower emits 58 roles / 126,913 UTF-8 bytes. Freezing only the common parent at the entry transform changes exactly six RasterVS role bodies; other roles and all prototype bytes match. At (400.5,778.5) on the 1024-square logical viewport, current actor/room/solid front depths are 0.38855575 / 2.17972569 / 0.53275514. The frozen parent loses the actor and the solid then owns that ray. This is actual CPU triangle ownership, not native or rendered pixel parity.

From repository root, using the same pinned upstream CSL as the entry study:

```sh
S=references/farbrausch/studies/candytron/blau-raum-fx1-mid-three-owners
python "$S/derive_pose.py" /path/to/candytron_final_064.csl
python tools/nodewerkc.py validate "$S/mid-three-owners.nwgraph"
python "$S/check_pose.py" /path/to/candytron_final_064.csl
```

The original full callback, moving-light and extended-domain curve contracts, mixed-extent post, existing room/material approximation boundaries and displayed-frame acceptance remain unfinished. No master splice, no claim of new timeline coverage, no imported frames or audio, native or linked package claim. Source: [Farbrausch scene](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2644-L2746), [callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4425-L4433), [source keys](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4057-L4079), [CC BY 3.0 source data](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).
