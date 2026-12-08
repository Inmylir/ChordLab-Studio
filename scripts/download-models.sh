#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
btc_commit=2682317be668032e6e4b269ded36adaa2ad57df0
build_dir="${CHORDLAB_MODEL_BUILD_DIR:-$ROOT/.local/models}"
python_cmd="${CHORDLAB_PYTHON:-python3.11}"
command -v "$python_cmd" >/dev/null || die "Python 3.11 and venv are required to convert BTC"
mkdir -p "$build_dir" model-configs
if [[ ! -f "$build_dir/btc/btc_model.py" ]]; then
  archive="$build_dir/btc.tar.gz"
  curl --fail --location --retry 2 --max-time 180 -o "$archive" "https://codeload.github.com/jayg996/BTC-ISMIR19/tar.gz/$btc_commit"
  mkdir -p "$build_dir/btc"
  tar -xzf "$archive" --strip-components=1 -C "$build_dir/btc"
fi
"$python_cmd" -m venv "$build_dir/venv"
py="$build_dir/venv/bin/python"
"$py" -m pip install -r backend/requirements.txt
"$py" -m pip install torch==2.10.0+cpu --index-url https://download.pytorch.org/whl/cpu
"$py" -m pip install pyyaml==6.0.3 onnx==1.20.1
export CHORDLAB_BTC_SOURCE="$build_dir/btc" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
"$py" evaluation/export_btc.py model-configs
printf '%s\n' 'BTC verified. The backend build installs the pinned Basic Pitch wheel; its ONNX checksum is verified before loading.'
