import hashlib
import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone

import boto3


def required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Falta la variable de entorno {name}")
    return value


def main() -> int:
    region = required_env("AWS_REGION")
    bucket = required_env("INPUT_BUCKET")
    input_key = required_env("INPUT_KEY")
    output_prefix = os.environ.get("OUTPUT_PREFIX", "output/")
    job_id = os.environ.get("AWS_BATCH_JOB_ID", "local")

    gpu_check = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if gpu_check.returncode != 0 or not gpu_check.stdout.strip():
        raise RuntimeError(
            "No se pudo consultar la GPU con nvidia-smi. "
            f"Código={gpu_check.returncode}; stderr={gpu_check.stderr.strip()}"
        )

    s3 = boto3.client("s3", region_name=region)
    response = s3.get_object(Bucket=bucket, Key=input_key)
    content = response["Body"].read()
    if not content:
        raise RuntimeError("El objeto de entrada de S3 está vacío")

    report = {
        "experiment": "PROP-001 tracer bullet",
        "status": "passed",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "job_id": job_id,
        "host": socket.gethostname(),
        "gpu_query": gpu_check.stdout.strip(),
        "input": {"bucket": bucket, "key": input_key, "bytes": len(content)},
        "input_sha256": hashlib.sha256(content).hexdigest(),
    }
    output_key = f"{output_prefix.rstrip('/')}/{job_id}.json"
    s3.put_object(
        Bucket=bucket,
        Key=output_key,
        Body=json.dumps(report, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    print(json.dumps({**report, "output_key": output_key}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # keep a useful failure message in CloudWatch Logs
        print(f"PROP-001 tracer failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
