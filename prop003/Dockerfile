# PROP-003 image: packaged on the user's PC, pushed to ECR, then pulled by Batch.
# Keep the CUDA base aligned with the already-working PROP-002 PyTorch image.
FROM nvidia/cuda:12.4.1-base-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TORCH_HOME=/tmp/prop003/torch \
    XDG_CACHE_HOME=/tmp/prop003/cache \
    HOME=/tmp/prop003/home \
    TMPDIR=/tmp/prop003

# Python and Git are needed to install the pinned ProPainter source; curl fetches
# only the three pretrained inference checkpoints from the project's release.
# TMPDIR is set to the mounted scratch path, so create it before apt configures
# packages such as ca-certificates that create temporary files during install.
RUN mkdir -p /tmp/prop003 && chmod 1777 /tmp/prop003 \
    && apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip git curl ca-certificates ffmpeg libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/python3 /usr/local/bin/python3

WORKDIR /app

# The weights release and the source-code commit are separate upstream artifacts.
# Pin the source commit so a later rebuild cannot silently follow a moving branch.
ARG PROPAINTER_REF=e870e79321c31b733e2031af5aa2fb1fe3ac7eec
RUN git init /app/ProPainter \
    && git -C /app/ProPainter remote add origin https://github.com/sczhou/ProPainter.git \
    && git -C /app/ProPainter fetch --depth 1 origin "${PROPAINTER_REF}" \
    && git -C /app/ProPainter checkout --detach FETCH_HEAD \
    && printf '%s\n' "${PROPAINTER_REF}" > /app/ProPainter/PROP003_SOURCE_COMMIT

# Match the tested PROP-002 CUDA wheel family; NumPy is held below 2 for the
# older image/video code in this upstream release.
RUN pip3 install --no-cache-dir --index-url https://download.pytorch.org/whl/cu124 \
    torch==2.6.0 torchvision==0.21.0
RUN pip3 install --no-cache-dir "numpy<2" boto3==1.40.46
COPY constraints.txt /app/constraints.txt
# Upstream lists lower bounds only; constraints prevent pip from selecting
# OpenCV 5 and NumPy 2, which are a different stack from this older model code.
RUN pip3 install --no-cache-dir -c /app/constraints.txt -r /app/ProPainter/requirements.txt

# Bake inference weights into ECR image once, avoiding runtime downloads from
# GitHub and keeping each Batch job reproducible. I3D is excluded because it is
# only used for the repository's optional VFID evaluation, not inference.
RUN mkdir -p /app/ProPainter/weights \
    && curl -fL --retry 3 https://github.com/sczhou/ProPainter/releases/download/v0.1.0/ProPainter.pth \
        -o /app/ProPainter/weights/ProPainter.pth \
    && curl -fL --retry 3 https://github.com/sczhou/ProPainter/releases/download/v0.1.0/recurrent_flow_completion.pth \
        -o /app/ProPainter/weights/recurrent_flow_completion.pth \
    && curl -fL --retry 3 https://github.com/sczhou/ProPainter/releases/download/v0.1.0/raft-things.pth \
        -o /app/ProPainter/weights/raft-things.pth

COPY runner.py /app/runner.py

# Prepare the scratch mount with a non-root owner before Batch mounts it.
RUN chmod 700 /tmp/prop003 && chown -R 10001:10001 /tmp/prop003
USER 10001:10001

# The Batch job mounts a writable scratch volume at /tmp/prop003 while keeping
# the rest of the container filesystem read-only.
WORKDIR /app/ProPainter
ENTRYPOINT ["python3", "/app/runner.py"]
