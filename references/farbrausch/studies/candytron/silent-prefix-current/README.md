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
