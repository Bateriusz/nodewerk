# Generation 6: original point-light inputs

Event 3, generation6, original beats [160,208). The editable orbital scene is
still an approximation. This projection replaces its three invented point lamps
with five original light jobs, in their authored execution order. It retains
their actual RGB, gain, finite radius, nested local transforms and global-clock
Y motion; it does not recreate materials, original mesh receivers, light
attenuation, historical renderer selection or prove final visual fidelity.

The source is Farbrausch's final fr-014 Theta project. Supply your own copy;
the project and historical implementation sources are not included. The extractor
checks its SHA-256, named scene ancestry, connected viewport, light/transform
operators, root parameter program and echo2 spline. The inner point is translated
by its own group before the outer yaw and translation. Only root Y is updated;
X/Z and other spline lanes are not added to these lamps. Two half-speed global
beat phases replay the original bipolar motion. FHD, QHD and UHD do not acquire
separate light definitions. This study qualifies the FHD Common path only.

| Order | Original op byte offset | RGB (8-bit) | Common point radius | Source shadow flag |
|---|---:|---|---:|---|
| 0 | 102728 | 243, 248, 255 | 0.2109375 | off |
| 1 | 99348 | 243, 248, 255 | 0.5 | **on** |
| 2 | 104072 | 64, 75, 92 | 10.328125 | off |
| 3 | 104172 | 89, 100, 117 | 10.328125 | off |
| 4 | 103260 | 203, 255, 255 | 1.828125 | off |

The shadowed lamp is retained. For the **current 98 receivers only**, none can
lie inside its swept sphere: the smallest gap to a conservative per-receiver
swept box exceeds its radius by 1.5590 Common units. Its exclusion from current
occlusion work is therefore immaterial. A new receiver, wider radius or different
track must invalidate this proof. Never apply the no-shadow setting to the
entire reconstructed scene on the strength of this receipt. The source-stage
projection refuses any changed receiver graph or light asset.

To check against the licensed source and the camera-only visual peer:

    python -B orbital_lights.py /path/to/Theta-final.k
    python -B check_points.py /path/to/Theta-final.k /path/to/camera-only/orbital_transit.nwgraph

The second check compares the actual Common light tracks against a separate
source matrix/spline evaluation for all 1,001,740 ticks including the end
guard (maximum coordinate discrepancy under 0.000005 Common units), checks
the actual padded swept receivers, and checks changed foreground and unchanged
matte pixels. This is a CPU source-stage result, not a DXIL/device/image match.
