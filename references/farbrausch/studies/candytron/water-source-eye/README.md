# Candytron Water: exact held-pose occurrence and fixed source eye

The changed product leaf has two recipe-line changes: Water’s original fixed Viewport eye and its existing held key-seven actor’s cage. No timing, light/material/post/room, master or peer input changed. The previous historical Water study and its donor are retained unchanged.

Native camera source: [CSL scene and Viewport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2510-L2644), [mode and unscaled Q16 parameters](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genfx.cpp#L69-L130), [InitDir basis](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/_types.cpp#L1562-L1575). Mode 4 is LookAt using target minus eye. The true Z is −621057 Q16 and the target Y is −41920 Q16; their computed pitch rounds to the existing 4417. GenThree source clips 0.125 and 256 map to the existing quarter-scale 0.03125 and 64. Nodewerk emits a once-only common scale for world and eye. The old graph eye was already divided by four; correcting its source coordinate is not camera repositioning. Label 38 is common parent motion despite the authoring variable name “cam”.

Authored pose source: [compact asset and PAC license](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE). The packed initialization from seed74/seed123 establishes 18 boundary edges for the preceding 29-ring geometry, 606 allocated rows / 1172 edges / 586 faces at seed123, and 2,364 consumed draws. The intervening Bday decoder consumes 1,593 more before the Water actor packed byte 18,423. Water actor entry state 0x7600b73a regenerates key-seven geometry and UV with their original placement, one subdivision and reciprocal positions/ranks. This replaces the Rotate Josie donor without borrowing its positions or UV. It still holds key seven; original skeletal variation, deforming Water surface, moving lights and the exact native GDI glyph remain separate work.

The actual source key-seven sample at master tick 4,865,856 (phase Q16 28,768, Spline59 32,768) has a front actor depth 1.509581 on ray (429.5, 365.5), before the room at 18.234985. The old eye puts the old performer wholly behind the camera. The check independently evaluates the fixed source eye and actor path including translation. It is not a rendered image, DXIL proof, CI or RTX result. Prior full-master runs are historical, not rerun or presented as validation of this Water leaf.

For independent verification, obtain the exact previous Water leaf from Draft commit cd9769d4. Then, from the checkout with this candidate:

    python references/farbrausch/studies/candytron/water-source-eye/derive_water.py . PREVIOUS_WATER_NWGRAPH UPSTREAM_CSL UPSTREAM_PAC UPSTREAM_BABE_MESH --emit
    python references/farbrausch/studies/candytron/water-source-eye/check_water.py . PREVIOUS_WATER_NWGRAPH samples/candytron/water.nwgraph

No upstream binary, soundtrack, or original frame is copied into this patch.
