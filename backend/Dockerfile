FROM python:3.11-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/srv/backend \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 NUMBA_NUM_THREADS=1 NUMBA_CACHE_DIR=/data/models/numba
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libsndfile1 \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 studio \
 && useradd --no-log-init --uid 10001 --gid 10001 --home-dir /data studio \
 && install -d -o 10001 -g 10001 /data
WORKDIR /srv
COPY backend/requirements.txt backend/requirements-runtime-model.txt /tmp/
ARG CHORDLAB_WITH_DEMUCS=0
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && pip install --no-cache-dir --no-deps -r /tmp/requirements-runtime-model.txt
RUN if [ "$CHORDLAB_WITH_DEMUCS" = "1" ]; then \
      pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu 'torch==2.10.0+cpu' 'torchaudio==2.10.0+cpu' \
      && pip install --no-cache-dir 'demucs==4.0.1'; \
    fi
COPY backend/app /srv/backend/app
COPY model-configs/btc-large.* model-configs/btc-cl-int8.* model-configs/*LICENSE.txt /srv/model-configs/
USER 10001:10001
