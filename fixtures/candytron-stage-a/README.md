# Candytron Stage A probe source

This standalone target is not part of the ordinary build or diagnostics.
Do not start it without the approved parent, process-tree containment and
the separately received original inputs. Merely building this target cannot
validate the trace, adapter, first fault, transport or hardware.

The parent passes, in order: case role; hex process/session/case tokens;
SHA-256 of reconciled invocation identity; decimal session epoch from the
same Windows GetTickCount64 clock; hexadecimal current adapter LUID high
and low words, vendor/device/subsystem and DXGI driver QuadPart; then the
original root and shader paths. The current LUID must be freshly resolved
in the invocation, not read from a historical log. A validated parent must
cross-check DXGI, Windows and NVIDIA and derive its target PCI identity from
the shared hardware-evidence device registry before starting the process. It binds
the tool binary and actual raw stdout to its independent evidence ledger.
Tokens/identity strings are opaque to the probe; they do not prove parent
authentication on their own.

The worker makes no GPU dispatch, renders no frame and creates no fallback
device. It rejects different source bytes before opening DXGI, then binds
the explicit registry-approved adapter, checks subsystem and driver, and verifies the
created device's LUID. It makes one stock root call and, on success, one
stock compute PSO call. It emits bounded flushed JSONL with the original
loaded-byte hashes and explicit validity bits around both calls. It flushes each API return
before making any post-call telemetry query. Terminal
exit 41 denotes root/API failure, 42 PSO failure; 2–5 indicate input, adapter
or reporting failure, not a successful observation. A missing/malformed
terminal record is never an inferred device result. This source alone does
not supply the surrounding clocks, process-tree retirement, raw custody,
privacy boundary, workflow route, neutral rehearsal or physical release.

## Adapter-acquisition doubles

`python -B fixtures/candytron-stage-a/acquisition_controls.py` exercises the R1
call and parent-state contract with a scripted transport and a monotonic fake
clock. The controls are explicit, not ordinary pytest collection, and make no
system, driver, native probe or graphics calls. This increment has no live
collector, launcher, authorization, lease supervisor or diagnostic delivery.

The trusted transport must actually perform each call in its current
acquisition and only return that call's result. The contract binds reply to
request identity; it cannot authenticate a compromised transport that fabricates
a fresh reply. The case budget and retirement inputs are simulated. No raw
adapter or device identifiers, private digests, paths, or exception text belong
in the receipt; even a successful simulated receipt leaves historical runtime
identity unknown.
