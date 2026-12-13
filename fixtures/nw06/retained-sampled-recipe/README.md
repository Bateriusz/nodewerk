# NW-42 / #211 neutral retained sampling controls

The two 48×48 graphs are the exact stock renderer4 controls from the independently
reviewed [R1 reproduction](https://github.com/Bateriusz/nodewerk/issues/211#issuecomment-7664226915).
They have two synthetic receiver quads and one sampled 4×4 RGBA map. The black
arm changes only the map's RGB contents; alpha, geometry, receiver, and schedule
are unchanged. Neither reads an authored demo or original media. These files are
not production catalog entries.

The ordinary renderer4 packages retain their literal geometry. The raw RDL4
controls select renderer9 using the same fixture documents. The checked-in
`neutral-raw.nwgraph` is the renderer9 projection of `neutral.nwgraph` used for
native source validation, SDK and Studio round trips. The tests compare its
canonical bytes and check the complete source-selected RGR1 owner set, resource
family and access order.

The program comparison tests cover every ordinary source-selected slot and a
validly re-encoded same-entry black WorkCS donor. The default tests use synthetic
DXIL for these controls. For an explicit local Linux-only replay of real DXIL
under the same existing verifier tool pin, provide the validated
`linux_dxc_2024_07_31.x86_64.tar.gz` archive:

```sh
NW211_LINUX_DXC_ARCHIVE=/path/to/linux_dxc_2024_07_31.x86_64.tar.gz \
  python -m pytest -q tests/nw211_linux_dxc_control.py
```

The explicitly selected test is not part of default discovery. It authenticates the existing pinned DXC archive and compiles both
ordinary graphs. It compares Linux-to-Linux, not Windows-to-Linux, in the local
test adapter. It does not execute a shader, capture any frames, test a PE, or
qualify the new renderer or production delivery.
