# Generation 5 lattice · beats 288–320

Open `generation5.nwgraph` separately in Studio. The ordinary Common film runs
667,826 local ticks at 48 kHz. The master and shipping catalog stay unchanged.
This visual study adapts the [final Theta project](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k)
by Farbrausch under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
Keep the [full credits and license notice](../README.md#attribution-and-license-for-this-sample-and-its-packaged-content)
with adaptations.

Event 5 drives 727 through Select 725 and viewport 723. Cube 705, scale
706, Multiply 711/712/714 and Center 715 give a centered 16 × 16 × 16
lattice. One film unit represents 16 source units. The eight-unit edge
becomes a half extent of 0.25. Translate the even repeat by 0.5 on each
axis so centers lie between −7.5 and +7.5.

The camera samples cubic `campos5` and the forward axis of `camrot5`
at quarter beats, with adjacent samples at position wraps. Wrap each
coordinate into [−8,8) in source units before reflecting X and scaling.
Linear interpolation, fixed world up, normalized shot phase, finite far
plane and the 16:9 canvas approximate the original projection and motion.

The two Screen layers use the preceding highway's multiply/add convention.
Subtract 6,010,435 from each absolute ceil(beat × 480000/23) boundary.
Events 27, 29, 30 and 31 release white for four beats starting at
288, 296, 304 and 312. Event 38 rises to white over the last two beats.

A silver material and two authored lights expose the moving lattice.
The inner material selection, animated scene offset, fog and live image
content remain open. In particular this graph does not implement event 50
(reverse half phase), the two Gen9RT targets feeding materials 731/732,
or the score. The current frame-color bank is authoring-only. Do not count
this study as linked timeline coverage or a visual match.
