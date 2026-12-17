FROM nvidia/cuda:12.4.1-base-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TORCH_HOME=/tmp/torch \
    XDG_CACHE_HOME=/tmp/cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/python3 /usr/local/bin/python3

WORKDIR /app
COPY requirements.txt ./requirements.txt
# Instala PyTorch desde su índice oficial CUDA 12.4 y boto3 desde PyPI.
RUN pip3 install --no-cache-dir --index-url https://download.pytorch.org/whl/cu124 torch==2.6.0 \
    && pip3 install --no-cache-dir -r requirements.txt
COPY torch_probe.py ./torch_probe.py

USER 10001:10001
ENTRYPOINT ["python3", "/app/torch_probe.py"]
