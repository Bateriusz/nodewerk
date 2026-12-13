# Galloping Horse: release authoring brief

## Give this to the next author

Author a complete, self-contained procedural audiovisual production as an editable Nodewerk .nwgraph. Build an anatomically credible faceted brown horse with dark mane, tail and lower legs, sculpted body volumes, detailed head, four individually articulated limbs and convincing joint pivots. Use deliberate low-poly surfaces, targeting the reference's 2,500–3,500 horse-only triangles where the chosen representation permits a meaningful triangle count. Animate standing, walking, trotting, cantering and galloping with natural transitions, correct gait phasing, planted hooves, suspension and secondary motion. Present the horse against an attractive, layered low-poly landscape: winding earthen trail, meadow, fence, flowers, varied trees, hills, distant mountains, clouds, birds and butterflies. Add soft warm sunlight, coherent shadows, atmospheric depth, and touchdown-driven dust. Keep the horse the focal point. Show its form and movement from multiple cinematic camera angles.

Use the final NW-24 procedural score unchanged as the authoritative timeline; choreograph the full visual journey, camera cuts, gait changes and environmental accents around its musical sections. Deliver one graph for the entire film, editable and previewable in Studio and compilable to a self-contained executable through the documented Nodewerk workflow. No external models, textures or audio recordings, no custom production-specific rendering or playback code.

## Provenance and translation

This English adaptation comes from [NW-27](https://github.com/Bateriusz/nodewerk/issues/82).
The [model-bench horse plan (pinned revision)](https://github.com/8perezm/model-bench/blob/093e9b9674105dc2da2f796d5bbb020c89663e0c/horse-advanced/plan.md)
and [WikiWayne PL-085](https://wikiwayne.com/prompts/galloping-horse) were consulted on
2026-12-06 as analytical references. The accompanying assets, source geometry,
reference pictures, and motion data were not imported, traced, redistributed or
used as textures. The brief above is the issue author's Nodewerk adaptation,
not copied text from either reference.

Give the author this file, the [repository instructions](../../AGENTS.md), the
[toolchain](../../docs/ci/preflight.md), the [typed film composition example](../../productions/nw20/the_cube.nwgraph),
the [geometry schema](../../schemas/nw13-geometry-graph.v1.json), the
[scene schema](../../schemas/nw13-scene.v1.json) and the [merged NW-24 source instructions](../../productions/nw24/README.md).
Start from the operator catalog in that checkout, not a feature list from
another renderer. Stage the actual graph with its own peers before judging its
output. Check at least two consecutive stride cycles; a dramatic pose is not a
gait. Measure the horizontal displacement of each foot in contact, in world
space, after all parent transforms. Examine front and rear foreshortening and
the changing silhouette of the raised legs, not just the side silhouette.

The published model uses constructive fields with clipped diagonal planes,
not a triangle mesh: report components and field operations, not a fabricated
triangle count. Camera and anatomical shots use the ordinary camera graph,
not an interactive leaderboard UI. Use the existing shader/clock/presenter
unchanged. FHD is the shipping profile, and CPU reduced-raster visual studies
are labelled as evidence only, not a GPU performance benchmark.
