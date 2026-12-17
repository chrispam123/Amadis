"""PROP-003: run ProPainter on an S3 video plus a fixed binary mask."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3
import torch


WORK_ROOT = Path(os.environ.get("TMPDIR", "/tmp/prop003"))
SOURCE_COMMIT_FILE = Path("/app/ProPainter/PROP003_SOURCE_COMMIT")


def required_env(name: str) -> str:
    """Return a required environment variable with a useful failure message."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Required environment variable is missing: {name}")
    return value


def download_input(s3, bucket: str, key: str, destination: Path) -> Path:
    """Download one explicitly named S3 object into the job's temporary disk."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    s3.download_file(bucket, key, str(destination))
    if not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError(f"S3 input is missing or empty: s3://{bucket}/{key}")
    return destination


def probe_dimensions(path: Path) -> tuple[int, int]:
    """Read the first video/image stream dimensions using the FFmpeg tools in the image."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    streams = json.loads(result.stdout).get("streams", [])
    if not streams:
        raise RuntimeError(f"Could not read video dimensions: {path}")
    return int(streams[0]["width"]), int(streams[0]["height"])


def probe_video_duration(path: Path) -> float:
    """Read the actual video duration so website-provided metadata is never trusted."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    duration = float(result.stdout.strip())
    if duration <= 0:
        raise RuntimeError("Could not read a positive video duration.")
    return duration


def probe_audio(path: Path) -> dict | None:
    """Return metadata for the first audio stream, or None when the video is silent."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_name,channels,sample_rate,duration",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    streams = json.loads(result.stdout).get("streams", [])
    return streams[0] if streams else None


def mux_original_audio(
    silent_video: Path, source_video: Path, destination: Path
) -> str:
    """Combine ProPainter's video with the source audio, preserving video without re-encoding."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Keep the model output's video packets unchanged and take audio from the
    # original input. This adds sound without passing audio through ProPainter.
    base_command = [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i",
        str(silent_video),
        "-i",
        str(source_video),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-map_metadata",
        "1",
        "-c:v",
        "copy",
        "-movflags",
        "+faststart",
    ]

    # AAC is already supported by the MP4 inputs used in this experiment, so
    # stream-copy avoids another lossy encode. If another audio codec cannot
    # be muxed into MP4, fall back to AAC while leaving the processed video as-is.
    try:
        subprocess.run(
            [*base_command, "-c:a", "copy", str(destination)],
            check=True,
        )
        return "stream_copy"
    except subprocess.CalledProcessError:
        destination.unlink(missing_ok=True)
        subprocess.run(
            [*base_command, "-c:a", "aac", "-b:a", "192k", str(destination)],
            check=True,
        )
        return "aac_transcode_fallback"


def fit_within(width: int, height: int, max_width: int, max_height: int) -> tuple[int, int]:
    """Scale down to fit the limit while preserving aspect ratio; never upscale."""
    if min(width, height, max_width, max_height) < 1:
        raise ValueError("Video and maximum processing dimensions must be positive")
    scale = min(1.0, max_width / width, max_height / height)
    # H.264 yuv420p requires even dimensions. Round both dimensions down to even
    # values so the video and mask remain exactly aligned.
    target_width = max(2, int(width * scale) // 2 * 2)
    target_height = max(2, int(height * scale) // 2 * 2)
    return target_width, target_height


def resize_video(source: Path, destination: Path, width: int, height: int) -> Path:
    """Create a reduced working copy, retaining frame rate and any audio stream."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-vf",
            f"scale={width}:{height}:flags=lanczos",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(destination),
        ],
        check=True,
    )
    return destination


def resize_mask(source: Path, destination: Path, width: int, height: int) -> Path:
    """Resize the binary mask with nearest-neighbor sampling to preserve hard edges."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-i",
            str(source),
            "-vf",
            f"scale={width}:{height}:flags=neighbor,format=gray",
            "-frames:v",
            "1",
            "-update",
            "1",
            str(destination),
        ],
        check=True,
    )
    return destination


def main() -> None:
    started_at = datetime.now(timezone.utc)
    start_clock = time.monotonic()
    job_id = os.environ.get("AWS_BATCH_JOB_ID", "local")
    region = required_env("AWS_REGION")
    input_bucket = required_env("INPUT_BUCKET")
    output_bucket = os.environ.get("OUTPUT_BUCKET", input_bucket)
    video_key = required_env("INPUT_VIDEO_KEY")
    mask_key = required_env("INPUT_MASK_KEY")
    output_prefix = os.environ.get("OUTPUT_PREFIX", "output/prop003/").strip("/")
    experiment_name = os.environ.get("EXPERIMENT_NAME", "PROP-003")
    # Keep the original PROP-003 behavior by default; experiments can set a
    # shorter temporal window through the Batch job definition environment.
    subvideo_length = int(os.environ.get("SUBVIDEO_LENGTH", "80"))
    if subvideo_length < 1:
        raise ValueError("SUBVIDEO_LENGTH must be a positive integer")
    max_process_width = int(os.environ.get("MAX_PROCESS_WIDTH", "640"))
    max_process_height = int(os.environ.get("MAX_PROCESS_HEIGHT", "360"))

    # Use one temporary workspace for downloaded inputs, model caches and results.
    inputs_dir = WORK_ROOT / "inputs"
    output_dir = WORK_ROOT / "results"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    s3 = boto3.client("s3", region_name=region)
    source_video_path = download_input(
        s3, input_bucket, video_key, inputs_dir / "marked_input_original.mp4"
    )
    source_mask_path = download_input(
        s3, input_bucket, mask_key, inputs_dir / "mark_mask_original.png"
    )

    source_width, source_height = probe_dimensions(source_video_path)
    source_duration = probe_video_duration(source_video_path)
    source_audio = probe_audio(source_video_path)
    mask_width, mask_height = probe_dimensions(source_mask_path)
    if (mask_width, mask_height) != (source_width, source_height):
        raise RuntimeError(
            "The mask dimensions must match the source video: "
            f"video={source_width}x{source_height}, mask={mask_width}x{mask_height}"
        )

    # Web-submitted jobs pass strict limits that are checked against the media
    # itself before CUDA initialization or ProPainter inference. Older manual
    # experiments omit these variables and retain their previous resize flow.
    max_input_seconds = os.environ.get("MAX_VIDEO_SECONDS")
    max_input_width = os.environ.get("MAX_VIDEO_WIDTH")
    max_input_height = os.environ.get("MAX_VIDEO_HEIGHT")
    if max_input_seconds and source_duration > float(max_input_seconds) + 0.05:
        raise RuntimeError(
            f"Video duration {source_duration:.2f}s exceeds the {max_input_seconds}s limit."
        )
    if max_input_width and source_width > int(max_input_width):
        raise RuntimeError(
            f"Video width {source_width}px exceeds the {max_input_width}px limit."
        )
    if max_input_height and source_height > int(max_input_height):
        raise RuntimeError(
            f"Video height {source_height}px exceeds the {max_input_height}px limit."
        )

    process_width, process_height = fit_within(
        source_width, source_height, max_process_width, max_process_height
    )
    resized_for_inference = (process_width, process_height) != (source_width, source_height)
    if resized_for_inference:
        # Keep S3 inputs unchanged; ProPainter receives only these temporary copies.
        video_path = resize_video(
            source_video_path,
            inputs_dir / f"marked_input_{process_width}x{process_height}.mp4",
            process_width,
            process_height,
        )
        mask_path = resize_mask(
            source_mask_path,
            inputs_dir / f"mark_mask_{process_width}x{process_height}.png",
            process_width,
            process_height,
        )
    else:
        video_path = source_video_path
        mask_path = source_mask_path

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable; refusing to run ProPainter on CPU.")

    # A single PNG mask is intentionally passed to upstream inference; its reader
    # repeats a single mask over all frames, which matches this fixed watermark.
    command = [
        sys.executable,
        "/app/ProPainter/inference_propainter.py",
        "--video",
        str(video_path),
        "--mask",
        str(mask_path),
        "--output",
        str(output_dir),
        "--fp16",
        "--mask_dilation",
        "4",
        "--subvideo_length",
        str(subvideo_length),
    ]
    print(
        json.dumps(
            {
                "event": "starting_propainter",
                "job_id": job_id,
                "source_resolution": [source_width, source_height],
                "source_duration_seconds": source_duration,
                "processing_resolution": [process_width, process_height],
                "resized_for_inference": resized_for_inference,
                "command": command,
            }
        )
    )
    subprocess.run(command, check=True, cwd="/app/ProPainter")

    # Upstream writes a silent inpaint_out.mp4 plus masked_in.mp4. Preserve the
    # silent model result separately when we add the original sound afterward.
    result_dir = output_dir / video_path.stem
    inpaint_path = result_dir / "inpaint_out.mp4"
    masked_path = result_dir / "masked_in.mp4"
    if not inpaint_path.is_file() or inpaint_path.stat().st_size == 0:
        raise RuntimeError(f"ProPainter did not produce the expected output: {inpaint_path}")

    audio_report = {
        "source_has_audio": source_audio is not None,
        "source_audio_codec": source_audio.get("codec_name") if source_audio else None,
        "output_has_audio": False,
        "output_audio_codec": None,
        "handling": "none_source_silent",
        "silent_model_video": None,
    }
    silent_model_path = None
    if source_audio is not None:
        # ProPainter's output has no audio track. Rename it, then mux the
        # original video's audio into a final inpaint_out.mp4 for playback.
        silent_model_path = result_dir / "inpaint_video_silent.mp4"
        inpaint_path.replace(silent_model_path)
        audio_mode = mux_original_audio(silent_model_path, source_video_path, inpaint_path)
        audio_report.update(
            {
                "handling": audio_mode,
                "silent_model_video": silent_model_path.name,
            }
        )

    # Probe the completed file instead of assuming FFmpeg kept the audio track.
    output_audio = probe_audio(inpaint_path)
    if source_audio is not None and output_audio is None:
        raise RuntimeError("The final video is missing the original audio track.")
    audio_report.update(
        {
            "output_has_audio": output_audio is not None,
            "output_audio_codec": output_audio.get("codec_name") if output_audio else None,
        }
    )

    result_prefix = f"{output_prefix}/{job_id}"
    uploaded = []
    upload_items = [
        (inpaint_path, "inpaint_out.mp4", "video/mp4"),
        (masked_path, "masked_in.mp4", "video/mp4"),
    ]
    if silent_model_path is not None:
        upload_items.append((silent_model_path, "inpaint_video_silent.mp4", "video/mp4"))
    for local_path, output_name, content_type in upload_items:
        if local_path.is_file():
            key = f"{result_prefix}/{output_name}"
            s3.upload_file(
                str(local_path),
                output_bucket,
                key,
                ExtraArgs={"ContentType": content_type},
            )
            uploaded.append(f"s3://{output_bucket}/{key}")

    finished_at = datetime.now(timezone.utc)
    report = {
        "experiment": experiment_name,
        "method": "ProPainter video inpainting with a supplied fixed mask",
        "propainter_source_commit": SOURCE_COMMIT_FILE.read_text().strip(),
        "checkpoint_release": "v0.1.0",
        "job_id": job_id,
        "started_at_utc": started_at.isoformat(),
        "finished_at_utc": finished_at.isoformat(),
        "duration_seconds": round(time.monotonic() - start_clock, 3),
        "inputs": {
            "video": f"s3://{input_bucket}/{video_key}",
            "mask": f"s3://{input_bucket}/{mask_key}",
            "clean_reference_used_for_inference": False,
        },
        "audio_handling": audio_report,
        "resolution_handling": {
            "source_width": source_width,
            "source_height": source_height,
            "processing_width": process_width,
            "processing_height": process_height,
            "maximum_width": max_process_width,
            "maximum_height": max_process_height,
            "resized_for_inference": resized_for_inference,
            "aspect_ratio_preserved": True,
        },
        "execution": {
            "torch_version": torch.__version__,
            "torch_cuda_build": torch.version.cuda,
            "gpu_name": torch.cuda.get_device_name(0),
            "gpu_memory_bytes": torch.cuda.get_device_properties(0).total_memory,
            "fp16": True,
            "mask_dilation_pixels": 4,
            "subvideo_length_frames": subvideo_length,
        },
        "outputs": uploaded,
        "evaluation_note": (
            "This job reports execution and output locations only. Compare against the clean "
            "synthetic reference separately; the reference is not an inference input."
        ),
    }
    report_key = f"{result_prefix}/run.json"
    s3.put_object(
        Bucket=output_bucket,
        Key=report_key,
        Body=json.dumps(report, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    print(json.dumps({"event": "prop003_complete", "report": f"s3://{output_bucket}/{report_key}"}))


if __name__ == "__main__":
    main()
