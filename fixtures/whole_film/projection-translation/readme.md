# Neutral projected-material translation

`neutral.nwgraph` is an editable procedural two-pass graph with a plain box,
fixed axial camera, identity scene transform, and an asymmetric generated
eight-by-eight texture. It uses no source-demo constants, glyphs, or assets.
Its pass-1 X translation authors clock 3/2, 30000 samples per beat, Q16
endpoints -8192 and 24576, and the half-open local/master interval [0,40000)
for source beats [0,2). The ordinary fallback X is independently 0.375.

`neutral-film.nwgraph` links that unchanged child through the standard film
route. The procedural score is deliberately silent and only supplies the
ordinary 40000-tick film clock. Both use the existing FHD authored canvas
required by linked raster admission. The bounded native parameter witness
changes only the two output-size settings to 64x48 before ordinary export.

The zero material scale deliberately makes one texture coordinate apply
across the plate, giving the native parameter control an exact independent
color expectation. At tick 10000 the original endpoint produces X=0 and
blue code 96. Editing only `end_q16` to 139264 produces X=0.4375 and red
code 192 after the existing integer texture fade. Both use Y=0.5 and mip
zero. This is a material-parameter witness; the separate start004 room
checks moving spatial projection at its actual source scale.

The source checks edit and restore endpoint and clock values, reopen the
graph in Studio, and use ordinary direct/linked exports with explicit
nonrelease shader containers. Native DXIL and presented pixels require
the separately bounded Windows witness; portable tests do not supply them.
