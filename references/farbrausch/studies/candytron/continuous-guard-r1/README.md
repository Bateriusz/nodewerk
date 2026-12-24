# Stage A: private terminal tangent guard source boundary

Implements the narrow High DESIGN R1 coordinator decision in #413 (8015399722), study-local only. Nothing here is an ordinary graph operator, source registry, camera/affine reader, packaging path, player or accepted active clock. Existing v1 parsers and both shared legacy source emitters remain unchanged. No shader compile, native run, CI, CAT adoption, master splice or Windows/RTX claim.

The original Global42 callback Spline108 has a terminal point at Q16 phase 68,608, outside the stock active domain [0,65,536]. The private version-2 reader has an explicit separate tangent_guard field, validates zero T/C and 2–7 active keys ending at Q, one later guard up to 2Q, bounded signed components and outward active result. Only the guard's tangent contribution affects the last active interval. Active segment and key roster excludes the guard entirely. Evaluator rejects phase>Q. The standalone private emitted function returns false outside active phase instead of selecting the guard; no caller or graph registration. It uses the existing exact integer phase-ratio HLSL helper, independent precise multiply/add intermediates h0–h5, RNE signed Q16 offset and integer base addition, not legacy zero-T/C float division. Explicit active endpoint values use integer Q16 conversion. Source CPU oracle uses exact Fraction intermediate arithmetic; a separate CPU model uses binary32 packing and split quotient normalization. These tests are code/source checks, not actual shader execution or original x87 comparison.

Actual Global42 source translation [0,61570,0] -> [57088,61570,-71169], terminal guard offset zero. Midpoint phase 32,768 gives [35680,61570,-44481]; last active phase 65,535 and endpoint 65,536 both [57088,61570,-71169], with no guard phase sample. Actual source geometry pose evidence in the earlier [midpoint study](../blau-raum-fx1-mid-three-owners/README.md). Signed half-Q16 test gives +0.5,-0.5,+1.5 before rounding; with integer base [1,-1,3] returns [1,-1,5]. Non-power-of-two spans and bounded n/d near mantissa-rounding thresholds, invalid recipe/phase, public v2 refusal and legacy byte-equality are exercised. From repository root:

```sh
python references/farbrausch/studies/candytron/continuous-guard-r1/test_guarded_curve.py
python -m pytest -q tests/test_nw06_source_tcb.py
```

Local private controls 5 passed; existing stock v1 source TCB suite 6 passed using pinned pytest. Stage B scale and Stage C attached lights remain HOLD, including continuous admission work forecast, exact registry/integration ownership and actual source/runtime compatibility. This source experiment is not production-ready or a new clock authority.
