"""PROP-002 smoke test: verify PyTorch can run a small operation on the assigned GPU."""

import json
import os
import platform
import sys
from datetime import datetime, timezone

import boto3
import torch


def run_probe() -> dict:
    """Run a deterministic CUDA matrix operation and return a compact report."""
    report = {
        "experiment": "PROP-002",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "torch_version": torch.__version__,
        "torch_cuda_build": torch.version.cuda,
        "cuda_available": torch.cuda.is_available(),
        "operation": "128x128 float32 matrix multiplication on CUDA",
    }

    if not report["cuda_available"]:
        raise RuntimeError("PyTorch cannot access CUDA; refusing to report a successful GPU test.")

    device = torch.device("cuda:0")
    report["gpu_name"] = torch.cuda.get_device_name(device)
    report["gpu_total_memory_bytes"] = torch.cuda.get_device_properties(device).total_memory

    # Fixed inputs make each run's output checksum reproducible for the same PyTorch stack.
    generator = torch.Generator(device="cpu").manual_seed(2026)
    left = torch.rand((128, 128), generator=generator, dtype=torch.float32).to(device)
    right = torch.rand((128, 128), generator=generator, dtype=torch.float32).to(device)
    product = left @ right
    torch.cuda.synchronize(device)

    report["operation_success"] = bool(torch.isfinite(product).all().item())
    if not report["operation_success"]:
        raise RuntimeError("The CUDA matrix operation returned a non-finite value.")
    report["result_shape"] = list(product.shape)
    report["result_checksum"] = float(product.sum().item())
    report["result_device"] = str(product.device)
    return report


def main() -> None:
    report = run_probe()
    print(json.dumps(report, indent=2, sort_keys=True))

    bucket = os.environ["OUTPUT_BUCKET"]
    prefix = os.environ.get("OUTPUT_PREFIX", "output/prop002/")
    job_id = os.environ.get("AWS_BATCH_JOB_ID", "local")
    key = f"{prefix.rstrip('/')}/{job_id}.json"
    body = json.dumps(report, indent=2, sort_keys=True).encode("utf-8")
    boto3.client("s3", region_name=os.environ.get("AWS_REGION")).put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="application/json",
    )
    print(json.dumps({"s3_report": f"s3://{bucket}/{key}"}))


if __name__ == "__main__":
    main()
