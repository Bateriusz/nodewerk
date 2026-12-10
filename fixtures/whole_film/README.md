# Signal Lanterns

An original, independent whole-film regression: two emissive spheres, two
camera views, and two synthesized stereo tones on one 48 kHz score. The
first 4800 samples show an amber sphere and the next 4800 show a cyan sphere.
The second clip starts at local tick 4800. The score and presentation end
together at tick 9600, with no titles or silent coda.

`signal.nwgraph` is the project entry point. The composition imports the
`lantern` scene/geometry recipe as an internal fragment; there is intentionally
no standalone clip graph or score. `signal.song.json` and its editable
trajectory block generate the global NWAS4 score without external assets.

With the pinned DXC on PATH:

```sh
python tools/nodewerkc.py export fixtures/whole_film/signal.nwgraph out/film.nwp
```

This creates one NWP and the resource inputs for the normal whole-film player.
The package is not itself a Windows executable.

## Transit Rings: a genuine optional inline-ray comparison

`rings.nwgraph` is a second editable film. Three tilted toruses are seen from
opposite sides across the cut, sharing Signal's small procedural score. Its
ordinary NWP has different geometry from Signal; identical duration, score or
shader-slot numbers alone cannot authorize an optional payload. See the
[standalone film DXR procedure](../../docs/film-inline-dxr.md).
