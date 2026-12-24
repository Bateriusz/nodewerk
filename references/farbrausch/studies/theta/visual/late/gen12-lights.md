# Gen12-ende: original colour changes and point lights on the moving Arrow layer

This adds the warm and cool arrays to the [first beat of moving arrows](gen12-emitter.md), with the original 1815 viewport and a linked, silent two-phase composition. The emitter remains one authoring source; do not check generated film files into Git.

From this directory, choose a **new output directory**:

    python -B gen12_lights.py /path/to/theta_final.k out --check

Open `out/lights.nwgraph` in Studio for the 20,869-tick assembly, or `gen12-light-0.nwgraph` / `gen12-light-1.nwgraph` to edit the objects, lights and camera. There is still no splice into the 352-beat main study.

* Source lights 1795 and 1797 (byte offsets 211096/212100) feed scene Add → Multiply (offsets 213108/213568), then scene Add 1813 → viewport 1815. The six multiplier steps are identity first, then five powers of the original 0.168000013-turn Y rotation. Positions, ranges and amplification are taken from the two point operators. Six of twelve spheres are outside even the expanded full-frame camera for every sample of this beat: the envelope bounds the eye and the change in normalized direction from the actual camera keys; only copies 1, 2 and 3 of each light can affect displayed points. The separate warnlight gate ends at beat 512.
* Both saved 14-box programs store packed color to parameter 8. The constant base RGB passes through the original 8-bit store: `base + white × strobo(eventTime) × 2 × (stropulse(frac(frameBeat)) − .5)`. Both splines are **step**, not linear. The 1830 event uses its .202 span; the pulse uses the global beat. Over all 20,869 displayed samples there is one color change at local sample **3943**. The first pair is RGB (243,113,68)/(77,121,243); afterward it is (255,129,84)/(93,137,255). Both objects and camera move through this change without restarting. Two ordinary children encode the two different RGB states, with a matching zero-gain clock and no soundtrack.
* mat.Arrow 1839 is not a flat black paint merely because its word 28 is black. Its MultiFlags=3 enables a black ambient base and additive white diffuse pass (word 52, no texture/specular); its original base is single-sided. Each source Arrow has ten oriented faces; this shaded pass admits the front surfaces only. Source material 1.1 uses a filtered 32³ 8-bit volume built from `max(1−r²,0)` plus a normalizer cubemap. Here the stock point-light response uses that **analytic** falloff with finite-support face normals. This is not a bit-identical D3D9 material, original stencil/shadow pass, or full scene. The native Common sky on a miss, omitted siblings, post/blur/history and the source’s later composite remain outside the claim.
* At the second phase entry, FHD pixel (161,581) receives both sources: red falls by >.28 when 1795 is muted with geometry unchanged. At (490,462), muting 1797 takes blue from >.49 to zero without changing hit depth. The actual stock composition has two clips terminating at tick 20869, semantic digest `cec88294c0c7f360d5a935cd4ce0512379bf49caca974e5cbb80121519fd8913`. CPU/source linkage only, no DXC/native pixels or physical test.

Original source: [Exec_Scene_Multiply / Exec_Scene_Light](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genscene.cpp#L386-L467), [mat.Arrow pass construction](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmaterial.cpp#L245-L310), [attenuation table](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_start.cpp#L3448-L3481). [Attribution and CC BY-SA 3.0](../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content).

## Next editable beat [513,514)

    python -B gen12_lights.py /path/to/theta_final.k out-next --beat 513 --check

All four generated files for the first beat remain byte-identical with the default command. The new isolated variant starts at original sample **10,706,087**, continues the same 178 Arrow placements and viewport 1815, and ends before sample **10,726,957**. Its ordinary composition has three children, lengths **3943 + 16926 + 1**. The first packed RGB pair above returns in the **one final sample** at local tick **20869**, because the source ramp uses the binary32 beat, not the nominal integer partition used for the shot boundary. Dropping the short child changes the sampled timeline. The quantized colors alone do not distinguish a wrong time origin here; the camera and Arrow poses retain the absolute source clock. The zero-gain carrier supplies only 20,870 ticks of timing; no sound is reproduced.

The source camera's local eye displacement bound is below .034 world unit and its raw direction deviation from -Z below .011. Reapplying the conservative full-frame sphere/frustum bound admits the same six light owners; the closest excluded light retains over .42 world unit of separation after the reserve. At FHD pixel (480,420), blue falls from approximately .514 to .490 on the last adjacent tick while hit depth changes by less than .0001; muting original light 1797 takes both samples to zero without changing hit depth. The actual stock composition passes validation with three clips and digest `2ce32850ca2800b746ed4463c0132121774c0e5f1d8c36db839c75ed110b2dc2`.

Stock FHD source lowering also emits ten shader roles. A separate 3,026-sample pose check at the three child boundaries and interior ticks observes a maximum position error of .000246 world unit and yaw error .01054° against the absolute source pose evaluator. This is a sparse check, not an all-ticks bound.

The separate 85 rotating grid cubes, static torus background, source filtered attenuation, shadow and post/composite remain outside this editable Arrow layer. No production/sample master change or additional contiguous master coverage, native GPU render, RTX test or historical-pixel parity is claimed.

## Continuous Arrow layer [512,515), including new beat 514

From this directory, generate the same-directory scene peers into a **new** directory:

    python -B gen12_arrow_sequence.py /path/to/theta_final.k out-sequence
    python -B ../../../../../../tools/nodewerkc.py validate out-sequence/gen12-arrow-512-515.nwgraph

Open the generated copy of `gen12-arrow-512-515.nwgraph` in Studio. The tracked composition is an ordinary editable 8-clip graph, not a replacement for the production master. It joins the previously admitted source beats with [514,515) and preserves both one-tick tails. The 62,609 ticks are silent timing only. For a diagnostic of the new beat by itself, use `gen12_lights.py /path/to/theta_final.k new-out --beat 514 --check`.

The new beat occupies absolute samples [10,726,957,10,747,827). Its three intervals again have lengths 3943, 16926 and 1, but the 178 Arrow transforms and camera use the new absolute time. The loose individual composition digest is the same as beat 513 (same peer names, lengths and timing): it does **not** identify the visual content. At FHD pixel (400,460), the modeled red channel changes from .21743 to .20036 across the final two samples. Muting either original light group separates its color contribution without moving the hit. The frustum proof bounds eye translation by .034 and the raw forward deviation by .016 over this beat.

The 8-clip whole-film composition source-lowers at all three standard extents with 25 shader roles; no native pixels, RTX run, source background, shadow or production-master extension is claimed.

## Arrow on beats 518 through 520

Generate three independent editable compositions from the same pinned final project.

    python -B gen12_lights.py /path/to/theta_final.k out518 --beat 518 --check
    python -B gen12_lights.py /path/to/theta_final.k out519 --beat 519 --check
    python -B gen12_lights.py /path/to/theta_final.k out520 --beat 520 --check

Together they cover source samples [10810435,10873044) at 48 kHz. Each starts
with 3,943 low samples. Beats 518 and 520 return to low for one final
sample, while 519 ends bright. The three outputs contain eight clips.
Each clip retains 178 Arrow objects and six point lights. The check compares
positions and yaw against the absolute event clock and tests the prior beat
as a negative control. It lowers all three extents without packaging.
The world-up bound uses the unit forward and horizontal right vectors to
exclude only lamps outside the full camera envelope. These silent studies
do not modify the master or establish completeness of other viewport layers.

## Arrow on beats 521 through 527

From this directory, generate the next seven editable studies from the pinned
`theta_final.k` (see [source and attribution](gen12-camera.md)):

    for b in 521 522 523 524 525 526 527; do
      python -B gen12_lights.py /path/to/theta_final.k "out$b" --beat "$b" --check || break
    done

These cover the Arrow layer on [10,873,044, 11,019,131) at 48 kHz: 146,087
samples, in 19 clips. Each uses 178 placements and six lights. After the
3,943-sample low phase, beats 524 and 526 end bright. Beats 521, 523, 525 and
527 have one final low sample at offset 20,869; in beat **522** that return
is at **20,868**. Extending the preceding bright clip by one tick gives the
wrong color on each of these five tails.

The initial-axis bound used for the earlier camera angles does not qualify
these later shots. The new offline check uses the moving eye, forward and
horizontal right at **every integer presentation tick**. For each of the
other six source light spheres it requires the complete sphere to be outside
at least one frustum half-space, with a positive margin. The smallest measured
separation was 0.1538256 scene units (beat 527); a control placing an omitted
lamp in front of the camera is refused. No camera, lamp range, or source
geometry is altered to obtain this result.

The ordinary validator opens each generated `lights.nwgraph`; each study
source-lowers at FHD/QHD/UHD (seven roles for two clips, ten for three).
These are standalone Arrow compositions, not a shipping-master extension,
proof of other Gen12 layers, a native render, or a full-demo fidelity claim.
