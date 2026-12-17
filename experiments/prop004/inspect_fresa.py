"""Inspect the real pilot clip locally; does not upload or modify the source."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import imageio_ffmpeg


# Resolve local experiment data from the repository root, regardless of the working directory.
video_path = Path(__file__).resolve().parents[2] / "fresa.mp4"
reader = imageio_ffmpeg.read_frames(str(video_path), pix_fmt="rgb24")
meta = next(reader)
w, h = meta["size"]
selected = []
count = 0
for frame_bytes in reader:
    if count in (0, 1, 2, 10, 25, 50, 100, 119, 120, 150, 200, 239, 250):
        selected.append((count, np.frombuffer(frame_bytes, np.uint8).reshape(h, w, 3).copy()))
    count += 1
reader.close()

probe = subprocess.run(
    [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(video_path)],
    capture_output=True,
    text=True,
)
probe_text = probe.stderr
audio_lines = [line.strip() for line in probe_text.splitlines() if "Audio:" in line]
duration_lines = [line.strip() for line in probe_text.splitlines() if "Duration:" in line]

report = {
    "path": str(video_path),
    "file_size_bytes": video_path.stat().st_size,
    "resolution_width_height": [w, h],
    "fps": meta.get("fps"),
    "decoded_frames": count,
    "duration_seconds_from_frames": count / float(meta["fps"]),
    "audio_stream": audio_lines or ["No audio stream detected"],
    "container_duration": duration_lines,
}
print(json.dumps(report, indent=2))

# Contact sheet: full frame and a zoom of the lower-right watermark across time.
samples = [(idx, frame) for idx, frame in selected if idx in (0, count // 2, count - 1)]
if len(samples) < 3:
    samples = selected[:3]
full_w = 480
full_h = round(h * full_w / w)
crop = (int(w * 0.84), int(h * 0.70), w, h)
zoom_w = 420
zoom_h = round((crop[3] - crop[1]) * zoom_w / (crop[2] - crop[0]))
row_h = max(full_h, zoom_h) + 32
sheet = Image.new("RGB", (full_w + zoom_w + 12, row_h * len(samples)), "white")
draw = ImageDraw.Draw(sheet)
for row, (idx, frame) in enumerate(samples):
    top = row * row_h
    draw.text((0, top + 2), f"frame {idx}", fill="black")
    full = Image.fromarray(frame).resize((full_w, full_h), Image.Resampling.LANCZOS)
    sheet.paste(full, (0, top + 18))
    zoom = Image.fromarray(frame).crop(crop).resize((zoom_w, zoom_h), Image.Resampling.NEAREST)
    sheet.paste(zoom, (full_w + 12, top + 18))
sheet_path = Path(__file__).resolve().parents[2] / "prop004" / "outputs" / "fresa_inspection.png"
sheet.save(sheet_path)
print(f"Contact sheet: {sheet_path}")
