# ADR 0012: Production complexity is not an object count

Decision: the ordinary production film uses immutable indexed data for instances,
materials, curves, shots, scoped effects and acceleration, and offline code only
for distinct reachable field definitions. Common remains a complete non-DXR
renderer; DXR is a candidate selector, not another field implementation.
Sampled History follows the same camera and animation clock. The package loader
checks the typed table before its normal initialization upload. No runtime shader
compiler, graph interpreter or new vendor dependency is required.

The score is immutable, variable-size data. A load-time onset/interval index
and preallocated active voice pool isolate callback cost from score length.
Source composition, release compatibility and WASAPI are distinct from the
offline reference. Generated exports bind measured polyphony to a specific
score. Studio exposes validated film/geometry/score and export memory budgets; its
native preview uses the same package-bound actual voice peak with independent
native verification. Physical Studio and delivery acceptance remain separate.

Use the [limit register](../scalability/limit-register-v1.md),
[NFS1, rendering and effects](../scalability/film.md) and
[NWAS v3](../scalability/audio.md) as the format and admission references.
Performance acceptance remains a matched physical decision, not part of the
cost calculation. The original films are unchanged.
