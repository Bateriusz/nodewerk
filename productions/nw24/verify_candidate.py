"""Verify the approved authored score using the actual stock native offline player."""

import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import wave

import build_score as score

APPROVED_NWAS = "e47a38f46f6c90cc404092eb0e7cea21aa4efa0a17c6d9a2cd156d5f9facbc99"
MANIFEST = Path(__file__).resolve().parent / "score/galloping_horse.song.json"


def verify(root, offline, replay, output_flac):
    with TemporaryDirectory(prefix="nw24-verified-audio-") as sandbox:
        work = Path(sandbox)
        compiled = work / "galloping_horse.nwas"
        payload = score.compile_score(MANIFEST, compiled, score.modules(root))
        if sha256(payload).hexdigest() != APPROVED_NWAS:
            raise ValueError("the editable controls do not reproduce the approved NWAS4")
        pcm, first_csv = None, None
        for label in ("first", "repeat"):
            audio, csv = work / (label + ".wav"), work / (label + ".csv")
            result = subprocess.run([offline, compiled, audio, csv], check=True,
                                    capture_output=True, text=True)
            if result.stdout.splitlines() != ["NWAS_V4_CLIPPED_SAMPLES=0"]:
                raise ValueError("native clip count was nonzero or not reported")
            with wave.open(str(audio), "rb") as rendered:
                if (rendered.getframerate(), rendered.getnchannels(),
                    rendered.getsampwidth(), rendered.getnframes()) != (48000, 2, 2, score.FRAMES):
                    raise ValueError("native render clock, channels, encoding or endpoint differs")
                samples = rendered.readframes(score.FRAMES)
                if len(samples) != 4 * score.FRAMES or rendered.readframes(1):
                    raise ValueError("native PCM is truncated or contains an extra frame")
            plan = csv.read_bytes()
            # Check the sample plan as well as equality between executions.
            expected = ["frame,tick,sample", *(f"{i},{i*800},{i*800}"
                         for i in range((score.FRAMES+799)//800))]
            if plan.decode("ascii").splitlines() != expected:
                raise ValueError("unexpected native frame plan")
            if pcm is None:
                pcm, first_csv = samples, plan
            elif pcm != samples or first_csv != plan:
                raise ValueError("the two complete native replays differ")
        binary = work / "verified.s16le"
        binary.write_bytes(pcm)
        subprocess.run([replay, compiled, binary], check=True)
        if output_flac is not None:
            ffmpeg = shutil.which("ffmpeg")
            if ffmpeg is None:
                raise ValueError("FFmpeg is required only for optional FLAC output")
            flac = work / "verified.flac"
            subprocess.run([ffmpeg, "-v", "error", "-i", work/"first.wav", "-map_metadata", "-1",
                            "-c:a", "flac", "-compression_level", "8", flac], check=True)
            decoded = subprocess.check_output([ffmpeg, "-v", "error", "-i", flac, "-f", "s16le", "-"])
            if decoded != pcm:
                raise ValueError("decoded FLAC does not match the native PCM")
            with output_flac.open("xb") as target, flac.open("rb") as verified:
                shutil.copyfileobj(verified, target)
        print(f"Verified approved NWAS4, deterministic PCM, exact {score.FRAMES} frame endpoint.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--offline", type=Path, required=True, help="stock nw_audio_offline executable")
    parser.add_argument("--replay", type=Path, required=True, help="compiled verify_candidate.cpp executable")
    parser.add_argument("--flac", type=Path, help="optional new FLAC output path")
    args = parser.parse_args()
    verify(args.repo.resolve(strict=True), args.offline.resolve(strict=True),
           args.replay.resolve(strict=True), args.flac)


if __name__ == "__main__":
    main()
