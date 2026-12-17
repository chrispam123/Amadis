"""PROP-004 API: secure upload links, quota-checked Batch submission and status polling."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import boto3
from botocore.exceptions import ClientError


REGION = os.environ["AWS_REGION_NAME"]
BUCKET = os.environ["BUCKET_NAME"]
TABLE_NAME = os.environ["JOBS_TABLE"]
QUEUE = os.environ["BATCH_QUEUE"]
ONDEMAND_QUEUE = os.environ["BATCH_ONDEMAND_QUEUE"]
JOB_DEFINITION = os.environ["BATCH_JOB_DEFINITION"]
EDGE_SECRET = os.environ["EDGE_ORIGIN_SECRET"]
DAILY_JOB_LIMIT = int(os.environ["DAILY_JOB_LIMIT"])
MAX_VIDEO_BYTES = int(os.environ["MAX_VIDEO_BYTES"])
MAX_MASK_BYTES = int(os.environ["MAX_MASK_BYTES"])
MAX_VIDEO_SECONDS = int(os.environ["MAX_VIDEO_SECONDS"])
MAX_VIDEO_WIDTH = int(os.environ["MAX_VIDEO_WIDTH"])
MAX_VIDEO_HEIGHT = int(os.environ["MAX_VIDEO_HEIGHT"])
MAX_UPLOAD_INTENTS_PER_DAY = int(os.environ.get("MAX_UPLOAD_INTENTS_PER_DAY", "20"))
# Allow Batch six minutes to register a Spot GPU host and start the queued job
# before switching to the limited On-Demand fallback.
SPOT_WAIT_SECONDS = 360
ONDEMAND_WAIT_SECONDS = 120
DAILY_ONDEMAND_LIMIT = 2
SCHEDULER_GROUP = os.environ["CAPACITY_SCHEDULER_GROUP"]
SCHEDULER_ROLE_ARN = os.environ["CAPACITY_SCHEDULER_ROLE_ARN"]
CAPACITY_CHECK_LAMBDA_ARN = os.environ["CAPACITY_CHECK_LAMBDA_ARN"]

# Use the regional S3 endpoint so browser uploads reach the bucket's region
# directly and return its configured CORS headers without a global-endpoint redirect.
s3 = boto3.client("s3", region_name=REGION, endpoint_url=f"https://s3.{REGION}.amazonaws.com")
batch = boto3.client("batch", region_name=REGION)
dynamodb = boto3.resource("dynamodb", region_name=REGION)
# Use the raw client for transactions, whose values below are already in
# DynamoDB AttributeValue format; the resource client's serializer would wrap
# those values again and turn numeric operands into maps.
dynamodb_client = boto3.client("dynamodb", region_name=REGION)
scheduler = boto3.client("scheduler", region_name=REGION)
table = dynamodb.Table(TABLE_NAME)


def _response(status: int, payload: dict) -> dict:
    """Return JSON through API Gateway; API and website share the CloudFront origin."""
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(payload),
    }


def _body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        import base64

        raw = base64.b64decode(raw).decode("utf-8")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("El cuerpo debe ser un objeto JSON.")
    return parsed


def _header(event: dict, wanted: str) -> str:
    headers = event.get("headers") or {}
    for name, value in headers.items():
        if name.lower() == wanted.lower():
            return value or ""
    return ""


def _session_hash(event: dict) -> str:
    """Bind opaque job IDs to a browser session without storing its raw identifier."""
    session = _header(event, "x-session-id")
    if not 16 <= len(session) <= 128:
        raise ValueError("Falta una sesión válida del navegador.")
    return hashlib.sha256(session.encode("utf-8")).hexdigest()


def _today() -> str:
    """Use Madrid's calendar day, including daylight-saving changes, for the global quota."""
    return datetime.now(ZoneInfo("Europe/Madrid")).date().isoformat()


def _schedule_capacity_check(upload_id: str, phase: str, delay_seconds: int, retry: bool = False) -> None:
    """Schedule one independent timeout check so a browser poll is not required."""
    run_at = datetime.now(ZoneInfo("UTC")) + timedelta(seconds=delay_seconds)
    retry_suffix = f"-r{int(datetime.now(ZoneInfo('UTC')).timestamp()) // 60}" if retry else ""
    schedule_name = f"prop004-{phase.lower()}-{hashlib.sha256(upload_id.encode()).hexdigest()[:24]}{retry_suffix}"
    try:
        scheduler.create_schedule(
            Name=schedule_name,
            GroupName=SCHEDULER_GROUP,
            ScheduleExpression=f"at({run_at.strftime('%Y-%m-%dT%H:%M:%S')})",
            ScheduleExpressionTimezone="UTC",
            ActionAfterCompletion="DELETE",
            FlexibleTimeWindow={"Mode": "OFF"},
            Target={
                "Arn": CAPACITY_CHECK_LAMBDA_ARN,
                "RoleArn": SCHEDULER_ROLE_ARN,
                "Input": json.dumps({"source": "prop004.capacity-timeout", "detail": {"uploadId": upload_id, "phase": phase}}),
                "RetryPolicy": {"MaximumEventAgeInSeconds": 3600, "MaximumRetryAttempts": 5},
            },
        )
        print(json.dumps({"event": "capacity_check_scheduled", "phase": phase, "upload_id": upload_id}))
    except ClientError as exc:
        # A deterministic name makes retries idempotent. Other scheduling errors
        # are logged while status polling remains a fallback for this job.
        if exc.response["Error"]["Code"] == "ConflictException":
            return
        print(json.dumps({"event": "capacity_check_schedule_failed", "phase": phase, "code": exc.response["Error"]["Code"]}))


def _require_cloudfront(event: dict) -> bool:
    """Reject direct calls to the public API Gateway URL; CloudFront injects this secret."""
    supplied = _header(event, "x-prop004-edge-secret")
    return bool(supplied) and hmac.compare_digest(supplied, EDGE_SECRET)


def _presigned_post(key: str, content_type: str, max_bytes: int) -> dict:
    """Return a short-lived S3 form whose policy caps the actual uploaded object size."""
    return s3.generate_presigned_post(
        Bucket=BUCKET,
        Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[
            {"Content-Type": content_type},
            ["content-length-range", 1, max_bytes],
        ],
        ExpiresIn=600,
    )


def _create_upload(event: dict) -> dict:
    session_hash = _session_hash(event)
    body = _body(event)
    try:
        video_size = int(body.get("videoSize", 0))
        mask_size = int(body.get("maskSize", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("No se pudieron validar los tamaños de los archivos.") from exc
    if not 1 <= video_size <= MAX_VIDEO_BYTES:
        return _response(413, {"error": f"El vídeo debe ocupar como máximo {MAX_VIDEO_BYTES} bytes."})
    if not 1 <= mask_size <= MAX_MASK_BYTES:
        return _response(413, {"error": f"La máscara debe ocupar como máximo {MAX_MASK_BYTES} bytes."})
    if body.get("videoContentType") != "video/mp4" or body.get("maskContentType") != "image/png":
        return _response(415, {"error": "Se requiere un vídeo MP4 y una máscara PNG."})

    upload_id = secrets.token_urlsafe(18)
    day = _today()
    expiry = int((datetime.now(ZoneInfo("Europe/Madrid")) + timedelta(days=7)).timestamp())
    counter_key = f"UPLOADS#{day}"
    # Limit abandoned presigned uploads too; the daily job cap alone would not
    # prevent repeatedly uploading large files without submitting them.
    try:
        table.update_item(
            Key={"pk": counter_key},
            UpdateExpression="SET #count = if_not_exists(#count, :zero) + :one, expires_at = :expiry",
            ConditionExpression="attribute_not_exists(#count) OR #count < :limit",
            ExpressionAttributeNames={"#count": "count"},
            ExpressionAttributeValues={
                ":zero": 0,
                ":one": 1,
                ":limit": MAX_UPLOAD_INTENTS_PER_DAY,
                ":expiry": expiry,
            },
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return _response(429, {"error": "Se alcanzó el límite diario de preparaciones de archivos."})
        raise

    video_key = f"incoming/web/{upload_id}/video.mp4"
    mask_key = f"incoming/web/{upload_id}/mask.png"
    table.put_item(
        Item={
            "pk": f"JOB#{upload_id}",
            "upload_id": upload_id,
            "session_hash": session_hash,
            "state": "UPLOADING",
            "video_key": video_key,
            "mask_key": mask_key,
            "created_at": datetime.now(ZoneInfo("UTC")).isoformat(),
            "expires_at": expiry,
        },
        ConditionExpression="attribute_not_exists(pk)",
    )
    return _response(
        201,
        {
            "uploadId": upload_id,
            "videoUpload": _presigned_post(video_key, "video/mp4", MAX_VIDEO_BYTES),
            "maskUpload": _presigned_post(mask_key, "image/png", MAX_MASK_BYTES),
            "expiresInSeconds": 600,
        },
    )


def _mark_upload_ready(item: dict) -> bool:
    """Check the actual S3 objects before allowing the GPU job to be submitted."""
    video = s3.head_object(Bucket=BUCKET, Key=item["video_key"])
    mask = s3.head_object(Bucket=BUCKET, Key=item["mask_key"])
    if video["ContentLength"] > MAX_VIDEO_BYTES or mask["ContentLength"] > MAX_MASK_BYTES:
        return False
    if video.get("ContentType") != "video/mp4" or mask.get("ContentType") != "image/png":
        return False
    table.update_item(
        Key={"pk": item["pk"]},
        UpdateExpression="SET #state = :ready",
        ConditionExpression="#state = :uploading OR #state = :ready",
        ExpressionAttributeNames={"#state": "state"},
        ExpressionAttributeValues={":uploading": "UPLOADING", ":ready": "UPLOADED"},
    )
    return True


def _submit_job(event: dict) -> dict:
    session_hash = _session_hash(event)
    body = _body(event)
    upload_id = str(body.get("uploadId", ""))
    if not upload_id or len(upload_id) > 80:
        return _response(400, {"error": "Falta un identificador de subida válido."})
    key = f"JOB#{upload_id}"
    result = table.get_item(Key={"pk": key}, ConsistentRead=True)
    item = result.get("Item")
    if not item or item.get("session_hash") != session_hash:
        return _response(404, {"error": "No se encontró esta subida para la sesión actual."})
    if item.get("state") == "SUBMITTED" or item.get("state") in {"RUNNABLE", "STARTING", "RUNNING"}:
        return _response(202, {"jobId": upload_id, "status": item["state"]})
    # A previous attempt can finish both S3 uploads but fail before quota
    # reservation; permit retrying that verified upload without uploading again.
    if item.get("state") not in {"UPLOADING", "UPLOADED"}:
        return _response(409, {"error": f"La subida no se puede enviar desde el estado {item.get('state')}."})
    try:
        if not _mark_upload_ready(item):
            return _response(400, {"error": "Los archivos subidos no cumplen los límites permitidos."})
    except ClientError as exc:
        if exc.response["Error"]["Code"] in {"404", "NoSuchKey", "NotFound"}:
            return _response(409, {"error": "Falta subir el vídeo o la máscara a S3."})
        raise

    day = _today()
    expiry = int((datetime.now(ZoneInfo("Europe/Madrid")) + timedelta(days=7)).timestamp())
    # A single DynamoDB transaction serializes concurrent requests: at most ten
    # accepted jobs per Madrid day and at most one queued/running job globally.
    try:
        dynamodb_client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": TABLE_NAME,
                        "Key": {"pk": {"S": f"JOBS#{day}"}},
                        "UpdateExpression": "SET #count = if_not_exists(#count, :zero) + :one, expires_at = :expiry",
                        "ConditionExpression": "attribute_not_exists(#count) OR #count < :limit",
                        "ExpressionAttributeNames": {"#count": "count"},
                        "ExpressionAttributeValues": {
                            ":zero": {"N": "0"},
                            ":one": {"N": "1"},
                            ":limit": {"N": str(DAILY_JOB_LIMIT)},
                            ":expiry": {"N": str(expiry)},
                        },
                    }
                },
                {
                    "Put": {
                        "TableName": TABLE_NAME,
                        "Item": {
                            "pk": {"S": "GLOBAL#ACTIVE"},
                            "request_id": {"S": upload_id},
                        },
                        "ConditionExpression": "attribute_not_exists(pk)",
                    }
                },
                {
                    "Update": {
                        "TableName": TABLE_NAME,
                        "Key": {"pk": {"S": key}},
                        "UpdateExpression": "SET #state = :submitting, daily_key = :daily",
                        "ConditionExpression": "#state = :uploaded",
                        "ExpressionAttributeNames": {"#state": "state"},
                        "ExpressionAttributeValues": {
                            ":submitting": {"S": "SUBMITTING"},
                            ":uploaded": {"S": "UPLOADED"},
                            ":daily": {"S": f"JOBS#{day}"},
                        },
                    }
                },
            ]
        )
    except ClientError as exc:
        # Do not reveal whether another visitor is processing or the daily cap
        # was reached; both cases intentionally reject before AWS Batch.
        if exc.response["Error"]["Code"] == "TransactionCanceledException":
            return _response(429, {"error": "Ya hay un trabajo activo o se alcanzó el límite de 10 trabajos de hoy."})
        raise

    output_prefix = f"output/web/{upload_id}"
    try:
        submitted = batch.submit_job(
            jobName=f"web-{upload_id}",
            jobQueue=QUEUE,
            jobDefinition=JOB_DEFINITION,
            containerOverrides={
                "environment": [
                    {"name": "INPUT_BUCKET", "value": BUCKET},
                    {"name": "OUTPUT_BUCKET", "value": BUCKET},
                    {"name": "INPUT_VIDEO_KEY", "value": item["video_key"]},
                    {"name": "INPUT_MASK_KEY", "value": item["mask_key"]},
                    {"name": "OUTPUT_PREFIX", "value": output_prefix},
                    {"name": "EXPERIMENT_NAME", "value": "PROP-004-web"},
                    {"name": "MAX_VIDEO_SECONDS", "value": str(MAX_VIDEO_SECONDS)},
                    {"name": "MAX_VIDEO_WIDTH", "value": str(MAX_VIDEO_WIDTH)},
                    {"name": "MAX_VIDEO_HEIGHT", "value": str(MAX_VIDEO_HEIGHT)},
                ]
            },
        )
    except ClientError as exc:
        # AWS returned an explicit rejection, so undo the quota reservation and
        # lock. Network timeouts are deliberately left fail-closed because the
        # remote SubmitJob call may have succeeded without returning its reply.
        dynamodb_client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": TABLE_NAME,
                        "Key": {"pk": {"S": f"JOBS#{day}"}},
                        "UpdateExpression": "SET #count = #count - :one",
                        "ConditionExpression": "#count > :zero",
                        "ExpressionAttributeNames": {"#count": "count"},
                        "ExpressionAttributeValues": {":one": {"N": "1"}, ":zero": {"N": "0"}},
                    }
                },
                {
                    "Delete": {
                        "TableName": TABLE_NAME,
                        "Key": {"pk": {"S": "GLOBAL#ACTIVE"}},
                        "ConditionExpression": "request_id = :request_id",
                        "ExpressionAttributeValues": {":request_id": {"S": upload_id}},
                    }
                },
                {
                    "Update": {
                        "TableName": TABLE_NAME,
                        "Key": {"pk": {"S": key}},
                        "UpdateExpression": "SET #state = :failed",
                        "ExpressionAttributeNames": {"#state": "state"},
                        "ExpressionAttributeValues": {":failed": {"S": "SUBMISSION_FAILED"}},
                    }
                },
            ]
        )
        print(json.dumps({"event": "batch_submit_rejected", "code": exc.response["Error"]["Code"]}))
        return _response(502, {"error": "AWS Batch no aceptó el trabajo. Puedes volver a intentarlo."})

    # The lock uses upload_id (also in the Batch job name), so a fast terminal
    # event can release it even before this DynamoDB update completes.
    try:
        submitted_at = datetime.now(ZoneInfo("UTC")).isoformat()
        table.update_item(
            Key={"pk": key},
            UpdateExpression="SET #state = :submitted, batch_job_id = :batch_id, output_prefix = :prefix, capacity_phase = :phase, submitted_at = :now",
            ConditionExpression="#state = :submitting",
            ExpressionAttributeNames={"#state": "state"},
            ExpressionAttributeValues={
                ":submitted": "SUBMITTED",
                ":submitting": "SUBMITTING",
                ":batch_id": submitted["jobId"],
                ":prefix": output_prefix,
                ":phase": "SPOT",
                ":now": submitted_at,
            },
        )
    except ClientError as exc:
        # Batch already accepted this job. Keep the lock and counter; the next
        # status poll can find it by job name, or a terminal event can resolve it.
        print(json.dumps({"event": "job_record_update_deferred", "code": exc.response["Error"]["Code"]}))
    # This one-time EventBridge Scheduler timer performs the six-minute Spot
    # check even if the visitor closes the page before polling again.
    _schedule_capacity_check(upload_id, "SPOT", SPOT_WAIT_SECONDS)
    return _response(202, {"jobId": upload_id, "status": "SUBMITTED"})


def _release_active_lock(upload_id: str) -> None:
    """Release capacity only when the lock still belongs to this exact request."""
    try:
        table.delete_item(
            Key={"pk": "GLOBAL#ACTIVE"},
            ConditionExpression="request_id = :request_id",
            ExpressionAttributeValues={":request_id": upload_id},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def _handle_batch_event(event: dict) -> dict:
    detail = event.get("detail") or {}
    job_name = detail.get("jobName", "")
    status = detail.get("status", "")
    if not job_name.startswith("web-") or status not in {"SUCCEEDED", "FAILED", "CANCELLED"}:
        return {"ignored": True}
    upload_id = job_name[4:].removesuffix("-ondemand")
    current = table.get_item(Key={"pk": f"JOB#{upload_id}"}, ConsistentRead=True).get("Item", {})
    # Ignore terminal events from the canceled Spot attempt after On-Demand has replaced it.
    if current.get("batch_job_id") and current["batch_job_id"] != detail.get("jobId"):
        return {"ignored": True, "reason": "stale-attempt"}
    if status == "CANCELLED" and current.get("capacity_phase") in {"SWITCHING", "CANCELLING", "DONE"}:
        return {"ignored": True, "reason": "capacity-transition"}
    update_values = {
        ":state": status,
        ":batch_id": detail.get("jobId", ""),
    }
    table.update_item(
        Key={"pk": f"JOB#{upload_id}"},
        UpdateExpression="SET #state = :state, batch_job_id = if_not_exists(batch_job_id, :batch_id)",
        ExpressionAttributeNames={"#state": "state"},
        ExpressionAttributeValues=update_values,
    )
    _release_active_lock(upload_id)
    return {"handled": status, "requestId": upload_id}


def _find_recent_job(upload_id: str) -> dict | None:
    """Recover a just-submitted job if SubmitJob succeeded but its response timed out."""
    for status in ("SUBMITTED", "PENDING", "RUNNABLE", "STARTING", "RUNNING"):
        response = batch.list_jobs(jobQueue=QUEUE, jobStatus=status)
        for summary in response.get("jobSummaryList", []):
            if summary.get("jobName") == f"web-{upload_id}":
                return summary
    return None


def _submit_ondemand_attempt(item: dict, previous_job_id: str) -> bool:
    """Move one still-RUNNABLE Spot request to the limited On-Demand queue."""
    try:
        table.update_item(
            Key={"pk": item["pk"]},
            UpdateExpression="SET capacity_phase = :switching",
            ConditionExpression="capacity_phase = :spot AND batch_job_id = :batch_id",
            ExpressionAttributeValues={":switching": "SWITCHING", ":spot": "SPOT", ":batch_id": previous_job_id},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    day = _today()
    counter_key = f"ONDEMAND#{day}"
    expiry = int((datetime.now(ZoneInfo("Europe/Madrid")) + timedelta(days=7)).timestamp())
    try:
        table.update_item(
            Key={"pk": counter_key},
            UpdateExpression="SET #count = if_not_exists(#count, :zero) + :one, expires_at = :expiry",
            ConditionExpression="attribute_not_exists(#count) OR #count < :limit",
            ExpressionAttributeNames={"#count": "count"},
            ExpressionAttributeValues={":zero": 0, ":one": 1, ":limit": DAILY_ONDEMAND_LIMIT, ":expiry": expiry},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        batch.cancel_job(jobId=previous_job_id, reason="Sin capacidad Spot; límite diario On-Demand alcanzado")
        table.update_item(
            Key={"pk": item["pk"]},
            UpdateExpression="SET #state = :failed, capacity_message = :message, capacity_phase = :phase",
            ExpressionAttributeNames={"#state": "state"},
            ExpressionAttributeValues={":failed": "CAPACITY_EXHAUSTED", ":message": "Trabajo cancelado por falta de capacidad. Puedes volver a intentarlo más tarde.", ":phase": "DONE"},
        )
        _release_active_lock(item["upload_id"])
        return False

    batch.cancel_job(jobId=previous_job_id, reason="No se obtuvo capacidad Spot en 4 minutos; se intenta On-Demand")
    try:
        submitted = batch.submit_job(
            jobName=f"web-{item['upload_id']}-ondemand",
            jobQueue=ONDEMAND_QUEUE,
            jobDefinition=JOB_DEFINITION,
            containerOverrides={"environment": [
                {"name": "INPUT_BUCKET", "value": BUCKET}, {"name": "OUTPUT_BUCKET", "value": BUCKET},
                {"name": "INPUT_VIDEO_KEY", "value": item["video_key"]}, {"name": "INPUT_MASK_KEY", "value": item["mask_key"]},
                {"name": "OUTPUT_PREFIX", "value": f"output/web/{item['upload_id']}"},
                {"name": "EXPERIMENT_NAME", "value": "PROP-004-web"},
                {"name": "MAX_VIDEO_SECONDS", "value": str(MAX_VIDEO_SECONDS)},
                {"name": "MAX_VIDEO_WIDTH", "value": str(MAX_VIDEO_WIDTH)},
                {"name": "MAX_VIDEO_HEIGHT", "value": str(MAX_VIDEO_HEIGHT)},
            ]},
        )
    except ClientError as exc:
        table.update_item(
            Key={"pk": item["pk"]},
            UpdateExpression="SET #state = :failed, capacity_phase = :done, capacity_message = :message",
            ExpressionAttributeNames={"#state": "state"},
            ExpressionAttributeValues={":failed": "CAPACITY_EXHAUSTED", ":done": "DONE", ":message": "No se pudo iniciar el respaldo On-Demand. Puedes volver a intentarlo más tarde."},
        )
        _release_active_lock(item["upload_id"])
        print(json.dumps({"event": "ondemand_submit_rejected", "code": exc.response["Error"]["Code"]}))
        return False
    now = datetime.now(ZoneInfo("UTC")).isoformat()
    table.update_item(
        Key={"pk": item["pk"]},
        UpdateExpression="SET #state = :submitted, batch_job_id = :batch_id, capacity_phase = :phase, ondemand_submitted_at = :now",
        ConditionExpression="batch_job_id = :previous",
        ExpressionAttributeNames={"#state": "state"},
        ExpressionAttributeValues={":submitted": "SUBMITTED", ":batch_id": submitted["jobId"], ":phase": "ONDEMAND", ":now": now, ":previous": previous_job_id},
    )
    # A separate one-time timer enforces the two-minute On-Demand deadline
    # without relying on the frontend's next status request.
    _schedule_capacity_check(item["upload_id"], "ONDEMAND", ONDEMAND_WAIT_SECONDS)
    return True


def _handle_capacity_timeout(event: dict) -> dict:
    """Evaluate a scheduled capacity deadline independently of browser traffic."""
    detail = event.get("detail") or {}
    upload_id = str(detail.get("uploadId", ""))
    phase = detail.get("phase", "")
    if not upload_id or phase not in {"SPOT", "ONDEMAND"}:
        return {"ignored": True, "reason": "invalid-timeout-payload"}

    item = table.get_item(Key={"pk": f"JOB#{upload_id}"}, ConsistentRead=True).get("Item")
    if not item:
        return {"ignored": True, "reason": "job-record-missing"}
    # Duplicate or stale timer deliveries must never affect a later attempt.
    # A missing phase is recoverable only while a Spot submission is still being recorded.
    recoverable_spot_submit = phase == "SPOT" and item.get("state") == "SUBMITTING" and not item.get("capacity_phase")
    if item.get("capacity_phase") != phase and not recoverable_spot_submit:
        return {"ignored": True, "reason": "stale-capacity-phase"}

    batch_id = item.get("batch_job_id")
    if not batch_id and phase == "SPOT" and item.get("state") == "SUBMITTING":
        # Recover the rare case where Batch accepted the job but DynamoDB did
        # not receive its job ID before the original API invocation ended.
        recent = _find_recent_job(upload_id)
        if recent:
            batch_id = recent["jobId"]
            table.update_item(
                Key={"pk": item["pk"]},
                UpdateExpression="SET #state = :state, batch_job_id = :batch_id, capacity_phase = if_not_exists(capacity_phase, :phase), submitted_at = if_not_exists(submitted_at, :now)",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={
                    ":state": recent["status"],
                    ":batch_id": batch_id,
                    ":phase": "SPOT",
                    ":now": datetime.now(ZoneInfo("UTC")).isoformat(),
                },
            )
            item["batch_job_id"] = batch_id
            item["capacity_phase"] = "SPOT"
    if not batch_id:
        return {"ignored": True, "reason": "batch-job-id-missing"}

    described = batch.describe_jobs(jobs=[batch_id]).get("jobs", [])
    if not described:
        return {"ignored": True, "reason": "batch-job-not-found"}
    batch_status = described[0]["status"]
    print(json.dumps({"event": "capacity_timeout_checked", "phase": phase, "status": batch_status, "upload_id": upload_id}))

    if phase == "SPOT" and batch_status == "RUNNABLE":
        _submit_ondemand_attempt(item, batch_id)
    elif phase == "ONDEMAND" and batch_status == "RUNNABLE":
        try:
            table.update_item(
                Key={"pk": item["pk"]},
                UpdateExpression="SET capacity_phase = :cancelling",
                ConditionExpression="capacity_phase = :phase AND batch_job_id = :batch_id",
                ExpressionAttributeValues={":cancelling": "CANCELLING", ":phase": "ONDEMAND", ":batch_id": batch_id},
            )
            batch.cancel_job(jobId=batch_id, reason="Sin capacidad On-Demand tras 2 minutos")
            table.update_item(
                Key={"pk": item["pk"]},
                UpdateExpression="SET #state = :failed, capacity_phase = :done, capacity_message = :message",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={
                    ":failed": "CAPACITY_EXHAUSTED",
                    ":done": "DONE",
                    ":message": "Trabajo cancelado por falta de capacidad. Puedes volver a intentarlo más tarde.",
                },
            )
            _release_active_lock(upload_id)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
    elif batch_status in {"SUBMITTED", "PENDING"}:
        # Batch can briefly report an intermediate state before RUNNABLE. Keep
        # a one-minute one-time check alive so the deadline is enforced later.
        _schedule_capacity_check(upload_id, phase, 60, retry=True)
    return {"processed": True, "phase": phase, "batchStatus": batch_status}


def _job_status(event: dict, upload_id: str) -> dict:
    session_hash = _session_hash(event)
    item = table.get_item(Key={"pk": f"JOB#{upload_id}"}, ConsistentRead=True).get("Item")
    if not item or item.get("session_hash") != session_hash:
        return _response(404, {"error": "No se encontró este trabajo para la sesión actual."})

    state = item.get("state", "SUBMITTING")
    batch_id = item.get("batch_job_id")
    if state == "SUBMITTING" and not batch_id:
        recent = _find_recent_job(upload_id)
        if recent:
            batch_id = recent["jobId"]
            state = recent["status"]
            table.update_item(
                Key={"pk": item["pk"]},
                UpdateExpression="SET #state = :state, batch_job_id = :batch_id",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={":state": state, ":batch_id": batch_id},
            )
    if batch_id and state not in {"SUCCEEDED", "FAILED"}:
        described = batch.describe_jobs(jobs=[batch_id]).get("jobs", [])
        if described:
            state = described[0]["status"]
            phase = item.get("capacity_phase", "SPOT")
            now = datetime.now(ZoneInfo("UTC"))
            if state == "RUNNABLE" and phase == "SPOT":
                submitted_at = datetime.fromisoformat(item["submitted_at"])
                if (now - submitted_at).total_seconds() >= SPOT_WAIT_SECONDS:
                    _submit_ondemand_attempt(item, batch_id)
                    refreshed = table.get_item(Key={"pk": item["pk"]}, ConsistentRead=True).get("Item", {})
                    state = refreshed.get("state", state)
                    batch_id = refreshed.get("batch_job_id", batch_id)
                    item.update(refreshed)
                    phase = item.get("capacity_phase", phase)
            elif state == "RUNNABLE" and phase == "ONDEMAND":
                ondemand_at = datetime.fromisoformat(item["ondemand_submitted_at"])
                if (now - ondemand_at).total_seconds() >= ONDEMAND_WAIT_SECONDS:
                    try:
                        table.update_item(
                            Key={"pk": item["pk"]},
                            UpdateExpression="SET capacity_phase = :cancelling",
                            ConditionExpression="capacity_phase = :phase AND batch_job_id = :batch_id",
                            ExpressionAttributeValues={":cancelling": "CANCELLING", ":phase": "ONDEMAND", ":batch_id": batch_id},
                        )
                        batch.cancel_job(jobId=batch_id, reason="Sin capacidad On-Demand tras 2 minutos")
                        table.update_item(
                            Key={"pk": item["pk"]},
                            UpdateExpression="SET #state = :failed, capacity_phase = :done, capacity_message = :message",
                            ExpressionAttributeNames={"#state": "state"},
                            ExpressionAttributeValues={":failed": "CAPACITY_EXHAUSTED", ":done": "DONE", ":message": "Trabajo cancelado por falta de capacidad. Puedes volver a intentarlo más tarde."},
                        )
                        _release_active_lock(upload_id)
                        state = "CAPACITY_EXHAUSTED"
                    except ClientError as exc:
                        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                            raise
            if state in {"SUCCEEDED", "FAILED"}:
                table.update_item(
                    Key={"pk": item["pk"]},
                    UpdateExpression="SET #state = :state",
                    ExpressionAttributeNames={"#state": "state"},
                    ExpressionAttributeValues={":state": state},
                )
                _release_active_lock(upload_id)

    result = {"jobId": upload_id, "status": state, "capacityPhase": item.get("capacity_phase", "SPOT")}
    if state == "CAPACITY_EXHAUSTED":
        result["message"] = item.get("capacity_message", "Trabajo cancelado por falta de capacidad. Puedes volver a intentarlo más tarde.")
    elif state == "SUCCEEDED" and batch_id:
        output_prefix = f"output/web/{upload_id}/{batch_id}/"
        objects = s3.list_objects_v2(Bucket=BUCKET, Prefix=output_prefix).get("Contents", [])
        video = next((obj for obj in objects if obj["Key"].endswith("/inpaint_out.mp4")), None)
        if video:
            result["videoUrl"] = s3.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": BUCKET,
                    "Key": video["Key"],
                    "ResponseContentDisposition": 'inline; filename="prop004-result.mp4"',
                },
                ExpiresIn=3600,
            )
            result["downloadUrl"] = s3.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": BUCKET,
                    "Key": video["Key"],
                    "ResponseContentDisposition": 'attachment; filename="prop004-result.mp4"',
                },
                ExpiresIn=3600,
            )
        else:
            result["status"] = "FAILED"
            result["message"] = "Batch terminó, pero no se encontró el vídeo de salida."
    elif state == "FAILED":
        result["message"] = "El procesamiento no terminó correctamente. Revisa los límites del vídeo e inténtalo más tarde."
    return _response(200, result)


def lambda_handler(event: dict, context) -> dict:
    """Handle CloudFront API, Batch terminal and scheduled capacity events."""
    # EventBridge Scheduler invokes this same function at one-time job deadlines,
    # even when no browser is polling the status endpoint.
    if event.get("source") == "prop004.capacity-timeout":
        return _handle_capacity_timeout(event)

    # EventBridge invokes this same function directly for terminal Batch events.
    if event.get("source") == "aws.batch":
        return _handle_batch_event(event)

    if not _require_cloudfront(event):
        return _response(403, {"error": "Acceso no permitido."})
    try:
        path = event.get("rawPath", "")
        method = event.get("requestContext", {}).get("http", {}).get("method", "").upper()
        if method == "POST" and path == "/api/uploads":
            return _create_upload(event)
        if method == "POST" and path == "/api/jobs":
            return _submit_job(event)
        if method == "GET" and path.startswith("/api/jobs/"):
            job_id = path.rsplit("/", 1)[-1]
            if not job_id or len(job_id) > 80:
                return _response(400, {"error": "Identificador de trabajo no válido."})
            return _job_status(event, job_id)
        return _response(404, {"error": "Ruta no encontrada."})
    except ValueError as exc:
        return _response(400, {"error": str(exc)})
