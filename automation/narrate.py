"""Voice-over for the product video, with the free macOS `say` voices (no API key).

  python3 automation/narrate.py voice                 # 1. speak every caption of record_product.cjs, save durations
  node automation/record_product.cjs <db-url> <out>    # 2. record; captions stay up as long as their line
  python3 automation/narrate.py mix <out>/captions.json <video.mp4> <narrated.mp4>   # 3. lay the voice on the video

Each caption's spoken line starts when the caption appears (record_product.cjs logs the times), so the voice follows
the screen even when a step takes longer than usual. SYNAPSEIQ_VOICE picks the voice (default Samantha).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIPS = ROOT / "docs/demo/narration"
VOICE = os.environ.get("SYNAPSEIQ_VOICE", "Samantha")
RATE = os.environ.get("SYNAPSEIQ_VOICE_RATE", "185")


def captions() -> list[str]:
    source = (ROOT / "automation/record_product.cjs").read_text()
    return [json.loads(f'"{m}"') for m in re.findall(r'caption\("((?:[^"\\]|\\.)+)"', source)]


def clip(text: str) -> Path:
    import hashlib
    return CLIPS / f"{hashlib.sha256((VOICE + RATE + text).encode()).hexdigest()[:12]}.aiff"


def seconds(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return round(float(out), 2)


def spoken(text: str) -> str:
    # Read product names the way a person would.
    return text.replace("SynapseIQ", "Synapse I Q").replace("2nd Brain Labs", "Second Brain Labs").replace("MCP", "M C P") \
        .replace("SQL", "sequel").replace("URL", "U R L").replace("RDS", "R D S").replace("…", ",")


def voice():
    CLIPS.mkdir(parents=True, exist_ok=True)
    durations = {}
    for text in captions():
        path = clip(text)
        if not path.exists():
            subprocess.run(["say", "-v", VOICE, "-r", RATE, "-o", str(path), spoken(text)], check=True)
        durations[text] = seconds(path)
    (CLIPS / "durations.json").write_text(json.dumps(durations, indent=1))
    print(f"{len(durations)} lines, {sum(durations.values()):.0f} s of speech -> {CLIPS / 'durations.json'}")


def mix(timeline_path: str, video: str, output: str):
    timeline = json.loads(Path(timeline_path).read_text())
    inputs, filters = ["-i", video], []
    for index, item in enumerate(timeline, start=1):
        inputs += ["-i", str(clip(item["text"]))]
        delay = int(item["at"] * 1000)
        filters.append(f"[{index}:a]adelay={delay}|{delay},aresample=44100[a{index}]")
    labels = "".join(f"[a{i}]" for i in range(1, len(timeline) + 1))
    graph = ";".join(filters) + f";{labels}amix=inputs={len(timeline)}:normalize=0,volume=1.0[voice]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "0:v",
                    "-map", "[voice]", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", output], check=True)
    print(f"wrote {output}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["voice"]:
        voice()
    elif sys.argv[1:2] == ["mix"] and len(sys.argv) == 5:
        mix(*sys.argv[2:])
    else:
        sys.exit(__doc__)
