# PROP-003 — ProPainter GPU tracer bullet

This block packages ProPainter as a Docker image. The image is built on the
local PC and pushed to the existing ECR repository. AWS Batch later pulls that
image with the EC2 instance role; the local AWS credentials are never copied
into the image.

## Inputs and outputs

- `input/prop003/marked_input.mp4`: synthetic marked video.
- `input/prop003/mark_mask.png`: one binary mask; white is the inpainting region.
- `output/prop003/<batch-job-id>/inpaint_out.mp4`: final ProPainter result, with the
  original audio added when the input contains an audio track.
- `output/prop003/<batch-job-id>/inpaint_video_silent.mp4`: raw silent video from
  ProPainter, retained when original audio is added to the final result.
- `output/prop003/<batch-job-id>/masked_in.mp4`: visualization of the dilated mask.
- `output/prop003/<batch-job-id>/run.json`: versions, GPU, output locations and
  whether/how the original audio was included.

The audio is never sent through ProPainter. After inference, FFmpeg combines the
processed video stream with the original input's first audio stream. It copies
the audio stream when the codec is compatible with MP4; otherwise it converts
the audio to AAC. The video stream is copied without re-encoding, and the source
audio is kept through its full duration. Inputs without audio remain silent.

The job receives only the marked video and mask. The clean synthetic reference
stays outside the inference inputs and is used later for separate evaluation.

The local image measures 11.1 GB uncompressed. PROP-003 uses the existing
30 GiB ECS root disk for the image and temporary files; the disk configuration
is left alone because changing it would replace the tested Batch compute
environment. The inputs and outputs are small synthetic clips, and the job
copies its outputs to S3 before the Spot instance stops.

## Build and push from PowerShell

Run these commands from the repository root after Terraform has created ECR.

```powershell
$AwsProfile = Read-Host "AWS CLI profile name"
$AccountId = (terraform -chdir=infra output -raw aws_account_id)
$Region = (terraform -chdir=infra output -raw aws_region)
$Repository = (terraform -chdir=infra output -raw ecr_repository_url)
$Registry = "$AccountId.dkr.ecr.$Region.amazonaws.com"

aws ecr get-login-password --profile $AwsProfile --region $Region |
  docker login --username AWS --password-stdin $Registry

docker build --platform linux/amd64 -t prop003-propainter:audio .\prop003
docker tag prop003-propainter:audio "$Repository`:prop004-audio-640"
docker push "$Repository`:prop004-audio-640"
```

The image includes ProPainter source commit
`e870e79321c31b733e2031af5aa2fb1fe3ac7eec` and the three pretrained inference
checkpoints from release `v0.1.0`. The source commit and model release are
separate so the code is pinned while the official checkpoint URLs remain clear.
This keeps model downloads out of the GPU job's startup.

## Prepare inputs and review before submission

Upload only the marked video and mask to the dedicated input prefix. Keep the
clean reference elsewhere so the inference role cannot read it.

```powershell
$Bucket = (terraform -chdir=infra output -raw s3_bucket_name)
aws s3 cp .\ALPHA-002\outputs\alpha002\marked_input.mp4 `
  "s3://$Bucket/input/prop003/marked_input.mp4" --profile $AwsProfile --region $Region
aws s3 cp .\ALPHA-002\outputs\alpha002\mark_mask.png `
  "s3://$Bucket/input/prop003/mark_mask.png" --profile $AwsProfile --region $Region

terraform -chdir=infra plan
```

Review the plan and confirm both S3 inputs before the first job. When ready,
submit one job to `prop001-tracer-gpu` using the Terraform output
`batch_propainter_job_definition`. The output video is written under
`output/prop003/<job-id>/inpaint_out.mp4`.
