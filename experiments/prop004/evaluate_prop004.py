"""Compare PROP-004 mask-size runs against ALPHA-002 synthetic clean truth."""
from __future__ import annotations

import argparse
from uuid import UUID
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import imageio_ffmpeg


# Resolve local experiment data from the repository root, regardless of the working directory.
ROOT = Path(__file__).resolve().parents[2]
ALPHA = ROOT / "ALPHA-002" / "outputs" / "alpha002"
OUT = ROOT / "prop004" / "outputs"



def decode(path: Path) -> np.ndarray:
    reader = imageio_ffmpeg.read_frames(str(path), pix_fmt="rgb24")
    meta = next(reader)
    width, height = meta["size"]
    frames = [np.frombuffer(frame, np.uint8).reshape(height, width, 3).copy() for frame in reader]
    reader.close()
    return np.stack(frames)


def measure(video: np.ndarray, truth: np.ndarray, selector: np.ndarray) -> dict:
    delta = video.astype(np.float32)[:, selector, :] - truth.astype(np.float32)[:, selector, :]
    mae = float(np.mean(np.abs(delta)))
    mse = float(np.mean(delta * delta))
    return {
        "mae": mae,
        "psnr_db": None if mse == 0 else float(10 * np.log10(255.0**2 / mse)),
        "pixels": int(selector.sum() * video.shape[0]),
    }


def main() -> None:
    # Use the caller’s own Batch job IDs instead of historical runs.
    parser = argparse.ArgumentParser(description=__doc__)
    for variant in ("narrow", "original", "wide"):
        parser.add_argument("--" + variant, required=True, type=UUID)
    runs = {name: str(value) for name, value in vars(parser.parse_args()).items()}
    truth = np.load(ALPHA / "data" / "evaluation_only" / "clean_reference.npy")
    mark = np.load(ALPHA / "data" / "evaluation_only" / "mask.npy").astype(bool)
    marked = decode(ALPHA / "marked_input.mp4")
    all_pixels = np.ones(mark.shape, dtype=bool)
    regions = {"all": all_pixels, "true_mark_region": mark, "outside_true_mark": ~mark}
    variants = {"marked_input": marked}
    mask_counts = {}

    if not np.array_equal(mark, np.asarray(Image.open(ALPHA / "mark_mask.png").convert("L")) > 0):
        raise ValueError("ALPHA-002 evaluation mask differs from the mask used to make the marked video.")

    for name, job_id in runs.items():
        folder = OUT / name / job_id
        metadata = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        expected_mask_name = {
            "narrow": "prop004_mask_narrow_2px.png",
            "original": "prop004_mask_original.png",
            "wide": "prop004_mask_wide_2px.png",
        }[name]
        if not metadata["inputs"]["mask"].endswith(expected_mask_name):
            raise ValueError(f"{name} run used unexpected mask: {metadata['inputs']['mask']}")
        mask_file = {
            "narrow": "mark_mask_narrow_2px.png",
            "original": "mark_mask_original.png",
            "wide": "mark_mask_wide_2px.png",
        }[name]
        actual_mask = np.asarray(Image.open(ROOT / "prop004" / "inputs" / "masks" / mask_file).convert("L")) > 0
        mask_counts[name] = int(actual_mask.sum())
        if not np.array_equal(actual_mask, np.load(ALPHA / "data" / "evaluation_only" / "mask.npy").astype(bool)) and name == "original":
            raise ValueError("Original PROP-004 mask is not identical to the reference watermark mask.")
        variants[name] = decode(folder / "inpaint_out.mp4")

    for name, video in variants.items():
        if video.shape != truth.shape:
            raise ValueError(f"{name} shape {video.shape} does not match clean reference {truth.shape}.")

    report = {
        "experiment": "PROP-004 mask-size comparison",
        "reference_used_for_inference": False,
        "reference": str(ALPHA / "data" / "evaluation_only" / "clean_reference.npy"),
        "alignment": {"frames": int(truth.shape[0]), "height": int(truth.shape[1]), "width": int(truth.shape[2])},
        "scoring_regions": "Fixed original synthetic watermark mask for every variant; this makes the runs comparable.",
        "input_mask_white_pixels": mask_counts,
        "metric_note": "MAE and PSNR are per RGB channel against uncompressed clean truth. Input and outputs are decoded from MP4, so codec effects contribute.",
        "results_vs_clean": {
            name: {region: measure(video, truth, selector) for region, selector in regions.items()}
            for name, video in variants.items()
        },
        "change_vs_marked_input": {},
    }
    baseline = report["results_vs_clean"]["marked_input"]
    for name in runs:
        report["change_vs_marked_input"][name] = {
            region: {
                "mae_reduction": baseline[region]["mae"] - report["results_vs_clean"][name][region]["mae"],
                "psnr_gain_db": report["results_vs_clean"][name][region]["psnr_db"] - baseline[region]["psnr_db"],
            }
            for region in regions
        }

    (OUT / "comparison_metrics.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")

    # Crop around the watermark to make the visual comparison easy to inspect.
    ys, xs = np.where(mark)
    margin = 20
    x0, x1 = max(0, xs.min() - margin), min(truth.shape[2], xs.max() + margin + 1)
    y0, y1 = max(0, ys.min() - margin), min(truth.shape[1], ys.max() + margin + 1)
    labels = ["Clean truth", "Marked input", "Narrow", "Original", "Wide"]
    frame_ids = [8, 24, 40]
    scale = 3
    crop_w, crop_h = (x1 - x0) * scale, (y1 - y0) * scale
    label_h = 28
    sheet = Image.new("RGB", (crop_w * len(labels), (crop_h + label_h) * len(frame_ids)), "white")
    draw = ImageDraw.Draw(sheet)
    for row, frame_idx in enumerate(frame_ids):
        images = [truth[frame_idx], variants["marked_input"][frame_idx], variants["narrow"][frame_idx], variants["original"][frame_idx], variants["wide"][frame_idx]]
        for col, (label, frame) in enumerate(zip(labels, images)):
            left, top = col * crop_w, row * (crop_h + label_h)
            draw.text((left + 4, top + 5), f"{label} — frame {frame_idx}", fill="black")
            crop = Image.fromarray(frame[y0:y1, x0:x1]).resize((crop_w, crop_h), Image.Resampling.NEAREST)
            sheet.paste(crop, (left, top + label_h))
    sheet.save(OUT / "comparison_contact_sheet.png")
    print(json.dumps(report, indent=2, allow_nan=False))
    print(f"Saved {OUT / 'comparison_metrics.json'}")
    print(f"Saved {OUT / 'comparison_contact_sheet.png'}")


if __name__ == "__main__":
    main()
