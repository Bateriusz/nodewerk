# Candytron level-3 stencil transport witness (portable)

Scope: [#290 M1](https://github.com/Bateriusz/nodewerk/issues/290#issuecomment-7767002542)
and [M1.1](https://github.com/Bateriusz/nodewerk/issues/290#issuecomment-7767062191).
This fixture checks an authored stream and a **Python** byte-address evaluator.
It does not build, inspect or run a shader or executable. It never authenticates
a GPU, driver, native artifact, receipt, successful PSO or hardware observation.
Stage A remains unchanged and is a separate, held, PSO-only diagnostic.

## Source custody and meaning

The immutable graph and generators are from Nodewerk
[`ddefa59378a6fd7e5fa42d28e7fcecec14167d06`](https://github.com/Bateriusz/nodewerk/tree/ddefa59378a6fd7e5fa42d28e7fcecec14167d06).
The graph pins `room_box`, `room_surface`, and the existing downstream affine
stages. The controls regenerate just the stock Grid/seed and L1–L3 HLSL using
the hash-checked mesh and the selected hash-checked emitter functions. Those
exact LF UTF-8 bytes have independently fixed SHA-256 identities in
`SOURCE_PINS`. No original package or developer toolchain is needed. The
[stock DXIL/root and chain receipt](https://github.com/Bateriusz/nodewerk/issues/290#issuecomment-7740566211)
and the [original-byte regeneration receipt](https://github.com/Bateriusz/nodewerk/issues/290#issuecomment-7766714071)
are separate inputs to any future native design. This program does not repeat
either receipt's original-binary custody check.

| Source role | Previous and output vertex counts | Target identity / dispatch |
|---|---:|---|
| Seed | 0 → 18 | Source `u0`; 1 × 64 lanes |
| L1 | 18 → 66 | `u0 → u1`; 260/78 at INIT 1175; 2 × 64 lanes |
| L2 | 66 → 258 | `u1 → u2`; 261/79 at INIT 1179; 5 × 64 lanes |
| L3 | 258 → 1,026 | `u2 → u7`, resources 132 → 133 in original FHD; 262/80 at INIT 1183; 17 × 64 lanes |

The reference directly parses the authenticated stock literals and replays seed,
L1, L2, L3 using separate binary32 rounding for multiply and add. The candidate
decodes the authenticated 774-word L2 buffer and exercises the raw byte-address
path with a distinct arithmetic loop. The verifier compares every L3 output word,
including zeros. At every reached lookup the expected index and weight addresses
and word values come from the independent literal sequence. Format: 1,027 LE
DWORD offsets followed by 11,522 ordered pairs of LE DWORD index and FP32 weight
bits. Index and weight begin at 4,108 and 4,112 bytes respectively, stride 8;
the 96,284-byte payload has no header, padding or trailing data. Inactive lanes
make no reads. No scene reduction, baked vertex upload or changed source order
is part of this fixture.

## Explicit local commands

Run the pure controls from the repository root with Python 3.10+ and the three
original LF source files available under `PINNED_SOURCE_ROOT`:

```text
python -B fixtures/candytron-stencil-contrast/controls.py PINNED_SOURCE_ROOT
```

The matched synthetic path uses the source-generated payload and an in-memory
L2 reference. It checks refusal of altered source, stale same-size L2, reordered
and same-size changed terms, offset and byte extent defects, aligned but wrong
candidate address selections and missing expected-zero writes. Independent
negatives share immutable input after source preparation; no default pytest
test module, workflow, runtime or test inventory changes.

To verify a separately prepared local candidate stream, supply exact stock
seeds/levels as UTF-8 HLSL, the L2 buffer (3,096 bytes, LE words) and immutable
raw recipe payload (96,284 bytes):

```text
python -B fixtures/candytron-stencil-contrast/contrast.py start.nwgraph seed.hlsl level1.hlsl level2.hlsl level3.hlsl previous.bin recipe.bin
```

Neither command performs a download, installs a tool, runs DXC or requests CI
or hardware. Native expanded-root proof, loaded-byte identity, immutable GPU
binding, same-root dispatch/readback, separate custody and execution approval
remain outside this increment.

## Separate RTX 4060 Ti observation

The [physical receipt](https://github.com/Bateriusz/nodewerk/issues/290#issuecomment-7767019724)
compares the original static module/root with the SRV form and its required
bindings. It is not the separately proposed identical-expanded-root M
comparison and is not patched RTX 5070 Ti startup evidence.

The portable pinned HLSL seed/L1/L2 replay produces L2 SHA-256 `5190f220db16676cc37112b295364affba9afe8b86c87b3cb9903ab8e89b256f`
and full L3 SHA-256 `a16ba413935b32b17455ab50abdcfcd4f5a7e1a9ec86e22c56c6d828eec5754d`.
A distinct, read-only cross-check narrowed the host mesh's binary64 L2 positions
once (L2 SHA-256 `80a59d765a5a0a6a96ee69221f09d3e4edb7ae6551a49d8ec6284d8cae3221d8`)
before replaying L3. That input reproduces both reported physical output
digests: `8724b5ba…` for full L3 and `8138beef…` for the report's
six-of-ten partial row followed by zeros. This explains the two digest paths
without independently establishing which 774 words were loaded on the RTX.
The host-narrowed L2 is deliberately rejected by the source-chain fixture.
Do not treat the reported byte boundary as a device-independent runtime policy.
