# Private local RTX observation

Use **only** the single download linked in the authenticated **RTX Artifacts** summary after the complete workflow has succeeded. The receipt gives the integrated main revision, workflow run and attempt. A failed, superseded or unverified packet cannot authorize this observation.

## Run on your Windows computer

1. Use a Windows 11 x64 desktop with a local NVIDIA RTX adapter, its normal driver and telemetry tools, a display that fits 1920 × 1080 and a working audio endpoint. You can leave Windows settings alone. The verified ZIP includes Python and both native helpers.
2. Save the original ZIP under its listed name in a fresh short folder. Open **Windows PowerShell** in that folder. Paste the entire generated command from the verified summary. It checks the download, extracts a fresh directory, checks the launcher and verifies every packet member.
3. If several candidate adapters are shown, copy one complete printed command in the same folder. It pins the original inventory row, checks the same ZIP again and starts a fresh extraction. Keep the first ZIP of results as well. If a probe, render or film fails, stop and retain the evidence. Do not retry the same packet.
4. Let the two small gallery captures run offscreen. Each captures one 160 × 90 frame at tick 540000. The original stock roof comes first. The selected roof follows only after a successful stock readback and retirement. Four ordinary 1080p players then open in sequence. Allow each one to finish. Closing a window early leaves that observation incomplete.
5. The players are Stairwell, Candytron, Debris Village Study and Theta. **Debris intentionally uses a silent technical clock.** Candytron and Theta use procedural marker scores. These builds do not claim original soundtracks or full reproduction fidelity. Music or silence on its own cannot establish endpoint or synchronization behavior.
6. Return only the printed `private-result-*.zip` files **privately in the original conversation**. Keep the original download until verification finishes. The results contain hardware identifiers, Windows host observations, local paths and raw diagnostic records. Do not attach them to public issues. Any separate comments on the image and audio are welcome.

The collector never uploads results. It requires no runner, checkout, installed Python, SDK, administrator action, tracing service or reboot. Optional power-profile failures can make comparative timings unavailable even when the physical identity checks pass.

## Operator and receiver

This opt-in path uses the existing RTX Artifacts manual workflow, the successful same-source Production run and its four final independently verified three-resolution artifacts. The handoff keeps the original unmodified FHD player, package, composition and receipt for each film. The ordinary Production run remains the authority for all extents. The Release setup builds the probe, Studio reader, graph helper and shader headers separately.

Before authorizing a local run, verify the current main commit, successful Production attempt and the existing candidate receipt. Independently compare both current gallery packages to the preserved original R3 inputs. A difference requires investigation before claiming the original-package discriminator. Hosted results do not establish physical acceptance.

```sh
gh workflow run rtx-artifacts.yml --ref main -f profile=film-local -f source="$MAIN_SHA" -f pr=0 -f production_run="$PRODUCTION_RUN" -f production_attempt="$PRODUCTION_ATTEMPT"
```

The dispatch alone does not qualify a packet. Wait for successful completion of all owners, including the Linux program replay and final authenticated receipt. The explicit PR-only selector `tests/test_ci_film_local_windows.py::test_release_and_choice_windows` uses nonrendering fixtures. It cannot certify Production attachments or a physical adapter.

On an independently trusted checkout of the qualified revision, use the three pins from the candidate receipt, the original ZIP and the private return. For an indexed choice, also pass `--prior` with the original inventory-only return.

```sh
python tools/ci/film_local_receive.py "$SERVICE_ZIP" "$PRIVATE_RESULT" --archive "$ARCHIVE" --index "$INDEX" --launcher "$LAUNCHER"
```

The receiver executes no returned code. The only potential public output is its allowlisted `nodewerk.film-local-summary.v1` projection. Keep raw records, errors, local identifiers, hashes of private results and operator feedback private. Incomplete results require first-failure inspection before a decision. A completed pair can survive a later incomplete film. A completed observation alone does not establish architectural coverage, visual parity, display timing, performance, audiovisual synchronization or final acceptance.
