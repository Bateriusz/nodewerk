# Theta sparks: isolated source/address controls

[Issue #295](https://github.com/Bateriusz/nodewerk/issues/295) ·
[R2.1 design](https://github.com/Bateriusz/nodewerk/issues/295#issuecomment-7767051224) ·
[scope of this increment](https://github.com/Bateriusz/nodewerk/issues/295#issuecomment-7767077450)

Run explicitly from the repository root with Python 3.12:

```text
python -ISB fixtures/theta-sparks-contrast/portable.py
```

This durable, on-demand source fixture takes **no arguments**. No pytest
discovery, workflow selection, native tooling, generated files or archive
reader. It pins five source files at `ddefa59378a6fd7e5fa42d28e7fcecec14167d06`
by SHA-256 (uniform CRLF checkouts accepted). They cover the film master,
Tripod child, procedural shader generator and its primitive/topology sources.
A source mismatch stops the control. This subset is not a build-input closure.

## What is checked

The pinned `geometry_sparks` seed is a 27-sector sphere with 20 bands, two
triangulated caps, cylindrical UVs and 21 normal-offset placements. The
[generator](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/tools/nw06_retained_procedural_shaders.py#L120-L200)
declares Latitude, Longitude, Upper, Lower, Span, Vertex, Edge, Corner and Face
in that relative order. The model omits the dead Mask and Uv0 declarations.
It proposes this order for a detached raw `t1 space0` payload, **not** an
ordering of globals in the stock DXIL. Edge count is pinned to the
[reported 4,812 words](https://github.com/Bateriusz/nodewerk/issues/295#issuecomment-7766810292),
not inferred from a manifold without seam aliases.

The checker enumerates a dense reference stream independently of the
model's byte operands. The model executes scalar load instructions, not
HLSL. A callback checks the actual byte address **before** reading a DWORD.
Every site/row/lane must read once from the right binding and preserve the
synthetic word and cast. Canonical payload identity is checked before the
reader runs. At every address a separate alternate sentinel challenges the
returned value: a correct decoy fetch followed by a fixed value is rejected.
This makes 50,964 qualified reads over all 25,482 logical words, including
addresses that a particular sphere may never read. It does not trace a
shader control-flow path. The asymmetric sentinels are deliberately **not**
valid sphere data. The controls include identical-payload cap-base swaps,
wrong cap contents, aligned wrong strides and lanes, invalid local indices,
view overrun, premature fetches, dead tables and a correct-value literal
that bypasses the load. Both the local and the raw-view guard witnesses
require zero callback attempts, including attempts the reader catches and
hides. For every lane of all nine modeled sites, the raw-view challenge
uses valid row/lane inputs and separately requires a Guard and zero fetches
at negative, misaligned, one-past-end and uint32 wraparound addresses.
The misaligned addresses remain inside the view with nonnegative operands;
the base, stride and selected lane displacement are challenged separately.
Likewise, the one-step out-of-range logical rows use otherwise valid raw
addresses so the view bounds cannot mask a missing row guard.
Mutation controls include omission of alignment while retaining extent
checks, and omission of the float and unsigned view guards separately.
An in-range read must make exactly one callback attempt, not merely one
successful read. There is no candidate seal to trust.

## Identity targets only: archive admission remains BLOCKED

These are historical targets from the [production receipt](https://github.com/Bateriusz/nodewerk/issues/295#issuecomment-7752771966)
and [FHD program requirement](https://github.com/Bateriusz/nodewerk/issues/295#issuecomment-7752999737),
not newly received or executable inputs. Production source
`22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3`, run `49661930456/1`,
verifier job `152987150523`, output `16939254849`. Do not substitute the
earlier #288 candidate package or another profile with the same shader.

| Target | SHA-256 |
| --- | --- |
| Published ZIP | `08fd37cb18d3e5139ba9eb89b994c7456ddbd78538104ac456ca12603904107b` |
| FHD EXE | `0bc8a886569224bc1e5dad9e23da69d37c3f7ec9f5225907bed5eed893338e8d` |
| Embedded FHD NWP | `ac4a82d6527fa3d14c04782eb000aa30fee3bc1365c7f1de5fbd2f5460f09aaf` |
| Generated HLSL (297,313 bytes) | `9296776e435a60f6dce5d6ea9fe069dd370ed8ab45ec54bd885ca1efffebb6a8` |
| Canonical IR | `784d254b55a16e9f09b60280ac3f985049baadc1d04365b3fe89776d46f08cd6` |
| Windows DXIL 655 (48,528 bytes) | `698cc1c77b51d2e266b5394cf24e2167211a9578274c62364a10933324a2ac5f` |
| Root 71 (268 bytes) | `a8ade3b30314fe931c798938f433d2ab6e7d5e687f6050e8064bfa569f27b7d4` |

FHD clip 7, local slot 607, RDL12 table 264 / row 6 / PARM 284 (304 bytes),
`RetainedV12ProceduralGeometryCS` / `cs_6_0`. Cue [2671305,3339131) at
48 kHz, local start zero. Dispatch 54×1×1 groups of 64, output indices
[19428,22830), 3,402 ordered 32-byte vertices, 21 independent 80-byte
Attributes rows (distance at byte 64, zero bytes 68–79). Downstream:
normal offset and cumulative placement, then scale 0.8899999856948853,
then Y translation −7.815000057220459.

No archive may be admitted without independent named-word identities for
all nine original tables **and** custody of the exact FHD receipt, program,
bindings and schedule. No checks here replace that proof, the eventual
candidate's decoded reachable loads, a separately authored geometry and
placement oracle, or actual detached root/view and PSO verification.
No stock root change, v5 packet change, execution release, diagnosis,
output-parity claim or hardware verdict.
