"""One-off local quality evaluation for the downloaded PROP-003 synthetic run."""
from __future__ import annotations

import argparse
from uuid import UUID
import json
from pathlib import Path

import numpy as np
from PIL import Image

import imageio_ffmpeg


# Resolve local experiment data from the repository root, regardless of the working directory.
ROOT = Path(__file__).resolve().parents[2]
ALPHA_DIR = ROOT / "ALPHA-002" / "outputs" / "alpha002"


def decode_mp4(path: Path) -> np.ndarray:
    reader = imageio_ffmpeg.read_frames(str(path), pix_fmt="rgb24")
    metadata = next(reader)
    width, height = metadata["size"]
    frames = [
        np.frombuffer(frame, dtype=np.uint8).reshape(height, width, 3).copy()
        for frame in reader
    ]
    reader.close()
    return np.stack(frames)


def scores(video: np.ndarray, truth: np.ndarray, selector: np.ndarray) -> dict:
    delta = video.astype(np.float32)[:, selector, :] - truth.astype(np.float32)[:, selector, :]
    mae = float(np.mean(np.abs(delta)))
    mse = float(np.mean(delta * delta))
    return {
        "mae": mae,
        "psnr_db": float("inf") if mse == 0 else float(10 * np.log10(255.0**2 / mse)),
        "pixels": int(selector.sum() * video.shape[0]),
        "channel_values": int(delta.size),
    }


def main() -> None:
    # Use the caller’s own Batch job IDs instead of historical runs.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_id", type=UUID)
    job_id = str(parser.parse_args().job_id)
    run_dir = ROOT / "prop003" / "outputs" / job_id
    truth = np.load(ALPHA_DIR / "data" / "evaluation_only" / "clean_reference.npy")
    mask_truth = np.load(ALPHA_DIR / "data" / "evaluation_only" / "mask.npy").astype(bool)
    mask_input = np.asarray(Image.open(ALPHA_DIR / "mark_mask.png").convert("L")) > 0
    marked = decode_mp4(ALPHA_DIR / "marked_input.mp4")
    output = decode_mp4(run_dir / "inpaint_out.mp4")

    if not np.array_equal(mask_truth, mask_input):
        raise ValueError("The evaluation mask differs from the mask supplied to ProPainter.")
    if marked.shape != truth.shape or output.shape != truth.shape:
        raise ValueError(
            f"Frame alignment/size mismatch: truth={truth.shape}, marked={marked.shape}, output={output.shape}"
        )

    regions = {
        "all": np.ones(mask_truth.shape, dtype=bool),
        "mark_region": mask_truth,
        "outside_mark": ~mask_truth,
    }
    report = {
        "experiment": "PROP-003 local synthetic evaluation",
        "job_id": job_id,
        "reference_used_for_inference": False,
        "reference": str(ALPHA_DIR / "data" / "evaluation_only" / "clean_reference.npy"),
        "inference_output": str(run_dir / "inpaint_out.mp4"),
        "baseline_input": str(ALPHA_DIR / "marked_input.mp4"),
        "mask": str(ALPHA_DIR / "mark_mask.png"),
        "alignment": {
            "frames": int(truth.shape[0]),
            "height": int(truth.shape[1]),
            "width": int(truth.shape[2]),
            "mask_pixels": int(mask_truth.sum()),
            "mask_matches_inference_input": True,
        },
        "metric_note": (
            "MAE and PSNR are computed per RGB channel against the uncompressed synthetic truth. "
            "The marked baseline and model output are both decoded from MP4; codec effects contribute."
        ),
        "marked_input_vs_clean": {
            name: scores(marked, truth, selector) for name, selector in regions.items()
        },
        "propainter_output_vs_clean": {
            name: scores(output, truth, selector) for name, selector in regions.items()
        },
    }
    for name in regions:
        before = report["marked_input_vs_clean"][name]
        after = report["propainter_output_vs_clean"][name]
        report.setdefault("change_vs_marked_input", {})[name] = {
            "mae_reduction": before["mae"] - after["mae"],
            "psnr_gain_db": after["psnr_db"] - before["psnr_db"],
        }

    destination = run_dir / "metrics.json"
    destination.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(report, indent=2, allow_nan=False))
    print(f"Saved: {destination}")


if __name__ == "__main__":
    main()
