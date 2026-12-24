# Global44 room: authentic midpoint light ownership

Open [mid-rig.nwgraph](mid-rig.nwgraph) in the normal graph reader/Studio. This is one detached editable visual sample at original beat 312, output tick **6,807,119**, phase 32768 in the [280,344) callback. It does not shorten or splice the master. The existing moving room graph freezes its lights at entry; this graph independently resolves the actual midpoint world position of the point light and the original Label41/Spline93 directional orientation under the same Label39/Spline89 common parent. The moving eye evaluates Spline92 rather than inheriting the room transform. The terminal ADD then MUL uses the original phase, not the cropped graph's local zero.

The original point moves from (-0.60402837, 0.93948364, 1.01244856) at entry to (0.61084202, -0.06056890, 0.12910961); directional basis from (-0.72418097, 0, -0.68960998) to (-0.41649728, 0.55517919, -0.71993477). Original eye Q16 (105011,47756,-121626), parent rotation (5376,-636801,-5504), independent directional rotation (0,22429,0). The distinct late draws are evaluated in source order. The stock graph accepts the one-tick ordinary Render11 sample. Local FHD lower emits 28 shader roles / 55,260 bytes; reverting only the two light nodes to their entry values changes exactly RasterVS roles 20 and 22; all other roles, geometry bytes and the interior (512.5,512.5) front depth 7.1319404 are unchanged. This is a source/code and CPU geometry comparison, not a rendered pixel or physical result.

From the repository root, using the same pinned upstream CSL as the existing study:

```sh
S=references/farbrausch/studies/candytron/blau-raum-fx5-mid-rig
python "$S/derive_rig.py" /path/to/candytron_final_064.csl
python tools/nodewerkc.py validate "$S/mid-rig.nwgraph"
python "$S/check_rig.py"
```

The [existing full-duration moving room](../blau-raum-fx5-room/README.md) remains unchanged. Its materials and geometry retain the earlier approximation boundaries. Animated light ports over the whole interval, performer, colored branch and actual original-renderer comparisons are still missing. No imported frames, audio, native or linked package claim; no new timeline credit. Source: [Farbrausch scene](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2766-L2835), [callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4377-L4388), [CC BY 3.0 source data](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).
