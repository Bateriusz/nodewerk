# Galloping Horse

A 4:04.117 procedural film on the unmodified NW-24 soundtrack. The horse
travels across a 526 m trail from the open gate to the last light; 16 camera
shots are joined by 15 cuts. The grass, flowers, landscape,
animals, horse and its motion are original authored fields and transform data.
No motion-capture file, image, model, font, reference track, FLAC or sample is
a runtime asset. See [the brief and sources](PROMPT.md).

[View seven rendered poses](evidence/views.png) · [Watch five gaits in motion](evidence/five-gaits.gif) · [Watch two gait transitions](evidence/transitions.gif)

## Open the editable project

From the repository root, stage a new folder. The film reader confines links
to ordinary sibling files, so the script copies the original editable NW-24
manifest and its eleven control blocks from the [score directory](../../productions/nw24/score).
They are not duplicated in Git. A distributed source folder already contains
that exact closure. To rebuild an extracted copy, set `NODEWERK_ROOT` to an
installed Nodewerk source checkout, or pass `-RepoRoot` to the build script.
For example, from a separately extracted editable folder the following command
uses the SDK named by the environment without requiring `-RepoRoot`:

```powershell
$env:NODEWERK_ROOT = 'C:\SDK\Nodewerk'
.\build.ps1 -Output C:\Build\horse-release -Dxc (Get-Command dxc.exe).Source
```

An explicit `-RepoRoot` overrides the environment. With neither setting,
the script uses the checkout two levels above its own file.

```powershell
python samples/galloping-horse/sample.py stage build/horse-edit
python tools/nodewerk_studio.py gui --graph build/horse-edit/galloping-horse.nwgraph
python samples/galloping-horse/sample.py inspect build/horse-edit
```

The top graph binds the clock, the linked visual graph and the score.
`prairie.nwgraph` is the **authoritative editable visual dependency**: open
it in Studio to edit the named solid fields, material, object animation or
camera. The named `film` node owns the scene and production settings;
the geometry nodes are real connected graph operators. Save the child in
place, reopen the parent and re-export the parent. There is no generator,
second authoritative scene JSON or imported media to reconcile.
`storyboard.json` and `contacts.json` are inspection data; neither controls the
runtime. One metre is one authored world unit.

Requires the **NW-31 linked-clip route**. Earlier versions rebuild clips from
legacy JSON peers and do not support this editable sample. See
[verification](VERIFICATION.md) for the measured baseline failure.

## CI artifact and build

The [editable release sample lane](../../docs/ci/editable-release-samples.md)
uses `delivery.json` to qualify the exact checked-in dependency closure.
Download the selected Windows Actions artifact, extract `galloping-horse-fhd.zip`
and run `galloping-horse.exe` without arguments. On the same ZIP, follow
`OPEN.md` to open the already-staged original graph from `editable/`.
The embedded package, separate score identity, source revision and hashes are
recorded in the archive receipts. The hosted checks do not prove physical
RTX frame pacing or live audio.

Target: Windows, D3D12 FL12.0/SM6.0 Common, native **1920×1080**.
Use the repository's supported Visual Studio developer shell and pinned
[release toolchain](../../docs/ci/preflight.md) including offline DXC 1.8.2407.
No compiler, Python, network, soundtrack file or runtime shader compilation
is required by the exported standalone EXE.

```powershell
.\samples\galloping-horse\build.ps1 -Output .\build\horse-release -Dxc (Get-Command dxc.exe).Source
& .\build\horse-release\galloping-horse.exe
```

The script calls the ordinary `nodewerkc export <graph> <file.exe>` path.
It intentionally fails on engine versions that reject generic whole-film EXE
export: **use the [NW-29-enabled release route](../../docs/whole-film-export.md)**. A renamed `the-cube.exe` is
not an acceptable substitute. Build output goes into a *new* directory.
The editable project remains in `source/`; the runtime product is one EXE.
The compiler also provides an independently verifiable copy of the exact native
package in its companion export directory. `--verify-assets` checks the
embedded package without opening display or audio endpoints; ordinary launch
runs the full film.

## A musical walk-through

| Time | Picture and movement |
|---|---|
| 0:00–0:22 | Neutral, breathing horse at the gate; slow departure into a four-beat walk. |
| 0:22–0:44 | Two-beat diagonal trot across a fence line, then a short canter to gather speed. |
| 0:43.960 | First principal musical entry (2,110,080): split the paired canter footfall into four beats and accelerate into side-tracking gallop. |
| 1:13–1:49.770 | The rhythm opens; canter recedes into the quiet middle passage (from 1:27.840). Approach through flowers and butterflies. |
| 1:49.770–2:11.720 | Trot away from camera, then low three-quarter canter into the ridge. |
| 2:11.720 | Second principal entry (6,322,560): return to a flying gallop with contact-driven dust and distant bird. |
| 2:50.5–3:38 | Cloud-shadow canter and the long gallop home. Distinct compositions and travel through non-repeating scenery, not repeated footage. |
| 3:38–4:04.117 | Canter falls to trot, then walk. At 4:00.040 (11,521,920) the horse settles; breathing, crest and tail remain alive until the exact audio endpoint. |

The five gaits, shot intervals and 48 kHz integer landmarks are recorded in
`storyboard.json`. The two front carpi and two rear hock chains are independently
keyed. Stance interpolation is checked *after* parent transforms; the hoof
center's height is not assumed to be the ground plane. Touchdowns also move
four procedural dust clumps, inactive below ground between contacts. The
warm key, cooler fill, occlusion and light falloff are evaluated by the stock
film renderer. The color-blocked distant hills are artistic atmospheric
depth, not a claim of participating-medium scattering.

**Geometry representation:** CSG signed-distance fields, not meshes. Clip
facets arise from intersections of rotated finite planes/slabs. Geometry is
not triangulated in the shipped Common path; there is no horse triangle count.
No custom shader, forced DXR mode or private rendering implementation.

**Audio:** [NW-24](../../productions/nw24/README.md) is the accepted,
rights-confirmed procedural score. Its native NWAS4 SHA-256 is
`e47a38f46f6c90cc404092eb0e7cea21aa4efa0a17c6d9a2cd156d5f9facbc99`;
11,717,632 native 48 kHz stereo frames, no coda, trim, stretch, loop or
additional hooves mixed into the music. No reference media accompanies this
sample. See [verification and measurement limitations](VERIFICATION.md).
