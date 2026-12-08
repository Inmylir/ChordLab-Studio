#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
ready
[[ -s model-configs/btc-large.onnx ]] ||
  die "Missing the BTC model. Supply the verified model or run bash scripts/download-models.sh"
compose config --quiet
compose build
compose up -d --wait --wait-timeout 200
bash scripts/healthcheck.sh
