# Global42: the room and extruded solid share one entry viewport

Open [entry.nwgraph](entry.nwgraph) in Nodewerk Studio. This joins the two existing editable components of the original cut **[264.8125, 280)**, master ticks **[5,777,597, 6,108,953)**, into one scene. The [room](../blau-raum-fx1-entry-room/) and the [seed-123 extruded object](../blau-raum-fx1-entry-object/) retain their separate meshes and material chains. Both inherit the same Label 39 parent and render with the same camera, lights, depth buffer and terminal color layers, not a composite of two images. The original [scene construction](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2695-L2740) adds the room before the third object. Mesh positions, camera and two lamp positions here represent the entry, not their complete movement. No new engine operator or audio is used.

On the geometry from this graph, a ray at (161.5, 778.5) on the 1024-square logical viewport meets the front of the solid at depth **0.631881**, ahead of the room at **2.105758**. At (511.5, 511.5) it meets the room at **3.553196** and misses the solid. Removing either mesh thus changes an independently selected depth, even though the two meshes use one viewport. These are geometric comparisons at entry, not captured final pixels.

From the repository root, with the original CSL at the pinned revision:

```sh
S=references/farbrausch/studies/candytron/blau-raum-fx1-entry-ensemble
python "$S/derive.py" /path/to/candytron_final_064.csl
python tools/nodewerkc.py validate "$S/entry.nwgraph"
python "$S/check_entry.py"
```

The check uses NumPy and the stock Studio application model. It checks mesh ownership, parent chains, both two-pass material chains, both rays, and edit/Undo/Redo/save/reopen without a preview device. The ordinary FHD validator accepted 27 nodes. There is no actor, animated common-parent proof, complete varying-extent spatial post or final material/font fidelity. This does not change the 23-cut shipping master, prove additional linked ticks, produce a Windows player, or establish GPU/RTX/CI acceptance.

Authoring data by Farbrausch, [Candytron 1.01, CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE). Attribution and limitations for each adapted mesh and material are in its linked component. No original frames or executable are used.
