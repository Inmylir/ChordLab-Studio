#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
ready
command -v curl >/dev/null || die "Install curl before downloading the Demucs checkpoint"
file="955717e8-8726e21a.th"
sha="8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4"
workspace="$(mktemp -d)"
trap 'rm -f -- "$workspace/$file"; rmdir -- "$workspace"' EXIT
curl --fail --location --proto '=https' --retry 2 --max-time 300 \
  --output "$workspace/$file" "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/$file"
printf '%s  %s\n' "$sha" "$workspace/$file" | sha256sum -c -
compose run --rm --no-deps -T worker python -c '
from hashlib import file_digest
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile
path = Path("/data/models") / sys.argv[1]
with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
    staging = Path(temporary.name)
    try:
        shutil.copyfileobj(sys.stdin.buffer, temporary)
        temporary.flush()
        with staging.open("rb") as blob:
            if file_digest(blob, "sha256").hexdigest() != sys.argv[2]:
                raise SystemExit("Demucs SHA-256 mismatch")
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)
' "$file" "$sha" < "$workspace/$file"
printf 'Verified checkpoint saved to /data/models/%s\n' "$file"
