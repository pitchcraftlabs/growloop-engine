"""Reel video maker: brand frames + free AI voiceover (edge-tts) -> 1080x1920 MP4 via ffmpeg."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import tempfile

from PIL import Image

import brand

FPS = 30
VOICE = os.environ.get("REEL_VOICE", "en-US-AndrewNeural")


def _probe_duration(p: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", p],
                         capture_output=True, text=True, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


def _tts(lines: list[str], tmp: str) -> list[str | None]:
    """One mp3 per scene. Returns None entries if TTS is unavailable (reel then uses text timing)."""
    try:
        import edge_tts  # free Microsoft neural voices
    except ImportError:
        return [None] * len(lines)

    async def run():
        paths = []
        for i, line in enumerate(lines):
            p = os.path.join(tmp, f"v{i}.mp3")
            if not line.strip():
                paths.append(None)
                continue
            try:
                await edge_tts.Communicate(line, VOICE, rate="+6%").save(p)
                paths.append(p if os.path.getsize(p) > 1000 else None)
            except Exception as e:  # noqa: BLE001
                print("TTS failed:", e)
                paths.append(None)
        return paths

    return asyncio.run(run())


def _ease(t: float) -> float:
    return 1 - (1 - min(max(t, 0.0), 1.0)) ** 3


def make_reel(scenes: list[dict], out_path: str, voice: bool = True) -> str:
    """scenes: [{tag?, text, highlight?, color?, sub?, app?, voice}]"""
    scenes = scenes[:8]
    with tempfile.TemporaryDirectory() as tmp:
        audio = _tts([s.get("voice", "") for s in scenes], tmp) if voice else [None] * len(scenes)
        durations = []
        for s, a in zip(scenes, audio):
            if a:
                durations.append(max(_probe_duration(a) + 0.45, 2.2))
            else:
                words = len((s.get("text", "") + " " + s.get("highlight", "") + " " + s.get("sub", "")).split())
                durations.append(min(max(words * 0.38, 2.6), 5.0))

        # ---- audio track: each scene's voice padded to its scene length
        wavs = []
        for i, (a, d) in enumerate(zip(audio, durations)):
            w = os.path.join(tmp, f"a{i}.wav")
            if a:
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", a, "-af", f"apad=whole_dur={d:.3f}",
                                "-ar", "44100", "-ac", "2", w], check=True)
            else:
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                                "anullsrc=r=44100:cl=stereo", "-t", f"{d:.3f}", w], check=True)
            wavs.append(w)
        lst = os.path.join(tmp, "list.txt")
        with open(lst, "w") as f:
            f.writelines(f"file '{w}'\n" for w in wavs)
        track = os.path.join(tmp, "track.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", track],
                       check=True)

        # ---- video frames piped to ffmpeg
        base = brand.reel_base(len(scenes))
        layers = [brand.reel_scene_layer(s, i, len(scenes)) for i, s in enumerate(scenes)]
        proc = subprocess.Popen(
            ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{brand.RW}x{brand.RH}",
             "-r", str(FPS), "-i", "-", "-i", track, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out_path],
            stdin=subprocess.PIPE)
        for layer, d in zip(layers, durations):
            n = int(round(d * FPS))
            still = None
            for k in range(n):
                t = k / FPS
                p = _ease(t / 0.45)
                if p >= 1 and still is not None:
                    proc.stdin.write(still)
                    continue
                frame = base.copy()
                lay = layer
                if p < 1:
                    a = lay.getchannel("A").point(lambda v, p=p: int(v * p))
                    lay = lay.copy()
                    lay.putalpha(a)
                frame.alpha_composite(lay, (0, int((1 - p) * 60)))
                data = frame.convert("RGB").tobytes()
                if p >= 1:
                    still = data
                proc.stdin.write(data)
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("ffmpeg failed while encoding reel")
    return out_path


def cover_frame(scenes: list[dict], out_path: str) -> str:
    img = brand.reel_base(len(scenes))
    img.alpha_composite(brand.reel_scene_layer(scenes[0], 0, len(scenes)))
    img.convert("RGB").save(out_path, "JPEG", quality=90)
    return out_path


if __name__ == "__main__":
    demo = [
        {"tag": "GAMER TIP", "text": "Stuck on a puzzle level?", "highlight": "Do this.", "voice": "Stuck on a puzzle level? Do this."},
        {"text": "Start from the end.", "highlight": "Not the start.", "color": "pink",
         "voice": "Start from the end, not the start."},
        {"text": "Find the piece", "highlight": "nothing else can reach.", "color": "green",
         "voice": "Find the piece nothing else can reach. That's your first move."},
        {"tag": "TRY IT", "text": "Practice it in", "highlight": "Spark Chain.", "app": "sparkchain", "color": "pink",
         "voice": "Practice it in Spark Chain. Join the beta, link in bio."},
    ]
    print(make_reel(demo, "/tmp/brand_demo/reel.mp4"))
