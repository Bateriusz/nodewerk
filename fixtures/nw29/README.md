# Historical portable transform regression fixture

`theta-tripod-array-legacy.nwgraph` preserves the exact bytes of
`samples/theta/tripod_array.nwgraph` at main commit
`af2e180cbdb9c71997dd54e19a8f1911b75c248b`. Git blob:
`1e86feeb4bf199dd9506a7951af518ac7093f001`. SHA-256:
`2b3fce4df3b3e1ee538812c4e27e14b3165ead9ff9ee507afa26d02da6ff10cd`.

The fixture retains the earlier Theta scene and its Farbrausch attribution,
under the same project and source terms documented in `samples/theta/README.md`.
It is a test input and is not included in the shipping demo catalog. The current
Tripod scene uses retained source16, while these two regression controls must
continue exercising the original NFS affine inverse and archived six-word
source-replay mismatch. The direct control reads this frozen graph. The linked
control copies the current, otherwise unchanged Theta master, score and peers,
and substitutes only this graph. Tests never query Git at runtime.
