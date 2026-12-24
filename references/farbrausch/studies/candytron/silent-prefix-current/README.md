# Current Candytron editable silent source prefixes

From the repository root:

```sh
python references/farbrausch/studies/candytron/silent-prefix-current/prepare.py 24 /tmp/candy-current24
python references/farbrausch/studies/candytron/silent-prefix-current/prepare.py 25 /tmp/candy-current25
```

Use a new directory for either command and open its `candytron.nwgraph` in Studio. These are **current editable source assemblies**, not new qualified CAT inputs, shipping masters, playable packages or rendered frames. The historical [23/24/25 controls](../silent-prefix/) and [filtered 25 assembly](../silent-prefix-global39-post/) retain their original code, pins and receipts. Their old 17-child roster intentionally refuses the corrected Water source; do not reinterpret a historical receipt as a current result.

This explicit successor selects the current 17-child roster SHA-256 `af55c01a873e02ea1f57669e5043a195ea0b0e4db8418a99eff6e1bb126d60e3`, including the corrected Water graph SHA-256 `49d40c423ee85802e68a6aff1ba87a0c0cd97560886d17b1ec8e038dd8f01aa3`. Every existing child is copied byte for byte. It reuses the exact pinned historical assembler in a private module instance, changing only the roster selection and cut 25's actual filtered source leaf. No new audio or original soundtrack is loaded: only the existing zero-gain, zero-velocity timing metadata is reused. The 23 existing clip nodes, edges and source references are unchanged.

| Cut | Original interval, ticks at 48 kHz | Editable leaf |
|---|---|---|
| 24 | [5,410,787, 5,541,693) | [Global38 room, pillow and filtered pass](../zusammenbruch2/) |
| 25 | [5,541,693, 5,777,597) | [Global39 turning room and ordered post](../zusammenbruch3-post/) |

Both additions use their original absolute bounds and start at local zero. The Global39 leaf uses the real diamond tap, colored subtraction and additive merge before its white multiplier. Both remain missing the documented source performer geometry and other effects; do not describe them as full original-scene parity. Cut 25's graph master is byte-identical to the historical silent 25 source master; only the child closure is different. No source artwork or original audio is added.

## Focused source checks

```sh
python references/farbrausch/studies/candytron/silent-prefix-current/test_prepare.py
python tools/nodewerkc.py validate /tmp/candy-current24/global38.nwgraph
python tools/nodewerkc.py validate /tmp/candy-current25/global39.nwgraph
```

On the exact current checkout the focused tests passed: actual stock headless Studio editor open, timeline length and half-open endpoint, label edit/undo, disk save/reopen with canonical NW-02 identity, all 17 peer bytes, selected new leaves, silent clock metadata and historical assembler pin. Existing output directory, invalid cut and changed Water/peer inputs are refused. Both leaf CLI validations passed with no diagnostics (Global38 28 nodes, Global39 19 nodes). Source-only timeline assemblies end at 5,541,693 / 5,777,597 ticks. The stock whole-film admission, actual CAT link, package, DXIL, Windows, RTX and visual fidelity were not tested or claimed. The 23-cut shipping sample and shared engine files are untouched; whole-film qualification remains with the existing CAT writer.

## Opt-in actual FX9 carrier-only variant

```sh
python references/farbrausch/studies/candytron/silent-prefix-current/prepare_carriers.py 25 /tmp/candy-current25-carriers
python references/farbrausch/studies/candytron/silent-prefix-current/test_carriers.py
```

The 24-cut option is also supported. Open the variant's `candytron.nwgraph`. This separately generated authoring variant selects the [original two moving carrier banks](../blau-raum-fx9-carriers/) at cut 18, **[3,914,912, 4,014,455)**, local zero, instead of the old approximate environment witness. All other source children, the remaining clip source references/order/durations, global timeline length, and existing silent timing metadata are byte-identical to the current control. The variant master names the scope `original carrier banks only`; the original placeholder remains available through the unchanged control script and sample.

This selects 72 original boxes per bank with distinct original Spline 73/74 transforms, the source camera and unlit carrier material, and the original Blur8/Crashzoom/subtract/smooth chain on the carriers only. The enclosing room, deforming heart/performer and its dynamic light remain missing. The source layer's documented stock geometry subdivision and original-driver rounding limits still apply. It is not a full scene replacement, new fidelity or CAT qualification.

Exact current source graph SHA-256 `5e5ac83ec0341e5b5479dc086a7e1b2c355414ddc7fcd7bb1b197883eae51f73` was rederived from the pinned visual CSL; stock leaf CLI accepted 14 nodes without diagnostics. Both generated variants pass stock headless Studio master open, exact cut boundaries and leaf local/source-clock check, independent three-phase owner motion, label edit/undo/disk reopen and all unchanged peer byte checks. Two focused tests pass including altered carrier input, occupied output and invalid cut refusals. No original soundtrack, new package, whole-film admission or link, native playback, RTX or production master change.

### Also select the actual Bday entry-room/post

```sh
python references/farbrausch/studies/candytron/silent-prefix-current/prepare_carriers.py 25 /tmp/candy-current25-carriers-bday --bday-post
```

This cumulative, opt-in selection replaces only the approximate/basic Bday child at cut 22, **[5,061,704, 5,353,516)**, local zero, with the [existing actual Bday entry-room/post graph](../bday-post/). The FX9 carrier-only variant and default current assembly remain reproducible and unchanged. The new Bday clip label explicitly says `scale held`. Its actual original camera, three ordered lamps, two material passes, 256² seed, six ordered Blur8/Crashzoom taps, RGB subtraction `(32,121,125)` with gain `340/255`, additive merge and original animated Spline41 white ADD are selected. Its geometry retains the exact entry scale; the source's animated Y scale is **not** present, and the original actor, star, moving extrusion and original glyph pixels are still missing. Do not equate this with the separately held continuous-positive-scale renderer adoption.

The Bday graph SHA-256 `f1b6b5f60a2e9cf0e89bface781babdb50a4a8cd4f3b62461a2187fef56fa5a2` was rederived from the pinned visual CSL; stock CLI accepted 18 nodes without diagnostics. Both cumulative 24/25 variants passed full current source/editor tests, exact unchanged peers including FX9, Bday local/master clock, static scale/no scale-curve and actual six tap/three lamp/animated ADD controls, label edit/undo/disk reopen and refusal of changed Bday input. Neither source variant is a package, CAT/admission receipt, shipping timeline or visual/device claim.
