#!/usr/bin/env bash
# Upgrade a v0.2.12 installation, or roll back the new release without restoring user data.
set -Eeuo pipefail
cd /opt/chordlab
umask 077
unset CHORDLAB_TAG
old=v0.2.12
new=v0.2.13
commit=4b18d55cc256532a1c4ebe77bf007f47e35c81e1
files=(backend/app/btc_onnx.py backend/app/chord_postprocess.py backend/app/contracts.py backend/app/main.py backend/app/worker.py frontend/src/chord-audio.js frontend/src/main.jsx)
assets=(frontend/src/voicing/credits.txt frontend/src/voicing/guitar.mp3 frontend/src/voicing/piano.mp3)
mkdir -p backups
exec 9>backups/release.lock
flock -n 9 || { echo "Another release is running" >&2; exit 1; }
work=$(mktemp -d backups/samples-v0213-XXXXXX)
echo "Release directory: $work"
mkdir "$work/next" "$work/previous"
cat > "$work/old.sha256" <<'OLD'
32a893f385e4d622bfbc00ad3c23e6bd36b9c7b33d283b18e1f461b7d16c6d1a  backend/app/btc_onnx.py
388a467acdd218270945fc0879d53cac07529f9033da27cc0297459d8c01ff89  backend/app/chord_postprocess.py
af7f90393aca07a0a28063fcac0793c32ad5b2b3ace37618e08dd0654cab5bac  backend/app/contracts.py
b425bf604a8d710cf06feae90fe7096304b859834f0737334f4e5fa7cd4070c3  backend/app/main.py
77ba8c34d79434db4968f13808a3e39c28a757eca7f3ffe2724b0cf11649aea9  backend/app/worker.py
491879d6ca9446caa40ba53ddd06789da06ef99d5ce4d841512f8ca31e690176  frontend/src/chord-audio.js
63c0a9cae9f805407e99975e71d444a6238d42c8e4d5551b315d0102e985aa13  frontend/src/main.jsx
OLD
cat > "$work/new.sha256" <<'NEW'
ba6dce1dc87459563168797bd72f95340789a172dd04508b797eb271d878a3c5  backend/app/btc_onnx.py
93bac19d1d5362337dc10f3ebb95ed86c58b9eae662cab1ee389b437283a65df  backend/app/chord_postprocess.py
2e9182dc5ec6bd94e502c02c3c9d00d5ff3d538d643ec942f99b9d40bdea32b6  backend/app/contracts.py
e218d78cfcaec2c48551685b05646aaae3dac931621165d94b5da2abaa61f784  backend/app/main.py
39e2829dff8f13798cad0882ee024e4ed2d608ff5d94801fa4e7509c128182a2  backend/app/worker.py
5f5a1a9c15078bd506af242335d701f61402fc8294a5acc1b45aca2165ccff08  frontend/src/chord-audio.js
66b0b6acd2457a4b5a8c08f29defa2b4e25fecf01b4c4491818f77b217e699c5  frontend/src/main.jsx
fca4dcb888d4c74e40142325f4290b2c79c1bf3e318d988305475b40a5e95cd9  frontend/src/voicing/credits.txt
392c3cf81020c04b7e6f7eed6b2f3fa31f02c9492c9e66959560c466f08a6c51  frontend/src/voicing/guitar.mp3
d8c326bd81a652e49f32e817a9b15f8365d66de57b56c4d979025d71bf8d44ba  frontend/src/voicing/piano.mp3
NEW

verify() {
  local expected file digest
  while read -r expected file; do
    if [[ $file == *.mp3 ]]; then
      digest=$(sha256sum < "$file")
    else
      digest=$(tr -d '\r' < "$file" | sha256sum)
    fi
    if [[ ${digest%% *} != "$expected" ]]; then
      echo "Unexpected source: $file" >&2
      return 1
    fi
  done < "$1"
}

idle() {
  docker compose exec -T api python -c '
from app.db import Job, engine, Session, select
with Session(engine) as db:
    if db.scalar(select(Job.id).where(Job.state.in_(["queued", "running"])).limit(1)):
        raise SystemExit("Analysis queue busy. Retry once idle.")'
}

activate() {
  docker compose up -d --no-deps --no-build --wait --wait-timeout 150 api worker
  docker compose up -d --no-deps --no-build --force-recreate --wait --wait-timeout 90 web
}

check_release() {
  local health caps
  health=$(bash scripts/healthcheck.sh)
  echo "$health"
  grep -Fq "\"version\":\"${1#v}\"" <<< "$health"
  caps=$(docker compose exec -T web wget -qO- http://127.0.0.1:8080/api/v1/system/capabilities)
  grep -Fq '"chord_engine":"btc-ismir19-btc-cl-int8-fusion"' <<< "$caps"
  if [[ $1 == "$new" ]]; then
    grep -Fq '"electronic-short"' <<< "$caps"
    grep -Fq '"multiview"' <<< "$caps"
    docker compose exec -T web sh -c '
      cd /usr/share/nginx/html/assets &&
      grep -q multiview index-*.js &&
      test -s piano-*.mp3 && test -s guitar-*.mp3 && test -s credits-*.txt'
  fi
}

mode=${1:-deploy}
case "$mode" in
  deploy) from=$old; to=$new; before=old; after=new ;;
  rollback) from=$new; to=$old; before=new; after=old ;;
  *) echo "Use deploy or rollback" >&2; exit 2 ;;
esac
[[ $(grep -c '^CHORDLAB_TAG=' .env) == 1 ]]
if grep -Fxq "CHORDLAB_TAG=$to" .env; then
  verify "$work/$after.sha256"
  check_release "$to"
  echo "Already running $to"
  exit 0
fi
grep -Fxq "CHORDLAB_TAG=$from" .env || { echo "Expected $from" >&2; exit 1; }
verify "$work/$before.sha256"
docker image inspect "chordlab-backend:$old" "chordlab-web:$old" >/dev/null
idle
if [[ $mode == deploy ]]; then
  curl -fLsS --retry 2 --connect-timeout 12 --max-time 90 -o "$work/source.tar.gz" "https://codeload.github.com/Inmylir/ChordLab-Studio/tar.gz/$commit"
  prefix="ChordLab-Studio-$commit/"
  tar -xzf "$work/source.tar.gz" -C "$work/next" --strip-components=1 "${files[@]/#/$prefix}" "${assets[@]/#/$prefix}"
else
  previous=$(cat backups/samples-v0213-active)
  [[ $previous =~ ^backups/samples-v0213-[a-zA-Z0-9]{6}$ ]]
  for file in "${files[@]}"; do
    install -D -m 0644 "$previous/previous/$file" "$work/next/$file"
  done
fi
(cd "$work/next" && verify "../$after.sha256")
for file in "${files[@]}"; do cp -p --parents "$file" "$work/previous"; done
cp -p .env "$work/previous/.env"
sed "s/^CHORDLAB_TAG=.*/CHORDLAB_TAG=$to/" .env > "$work/tagged"
chmod --reference=.env "$work/tagged"
chown --reference=.env "$work/tagged"

switched=0
restore() {
  trap - EXIT INT TERM HUP
  echo "Release failed, restoring $from" >&2
  for file in "${files[@]}"; do cp -p "$work/previous/$file" "$file"; done
  if (( switched )); then
    cp -p "$work/previous/.env" .env
    activate
    check_release "$from"
  fi
  exit 1
}
trap restore EXIT
trap 'exit 1' INT TERM HUP
for file in "${files[@]}"; do install -m 0644 "$work/next/$file" "$file"; done
if [[ $mode == deploy ]]; then
  for file in "${assets[@]}"; do
    if [[ -e "$file" ]]; then
      cmp -s "$work/next/$file" "$file" || { echo "Asset already exists with different content: $file" >&2; exit 1; }
    else
      install -D -m 0644 "$work/next/$file" "$file"
    fi
  done
  CHORDLAB_TAG="$new" docker compose --progress plain build api web
  docker run --rm --network none --memory=420m --cpus=1 -e CHORDLAB_DATA=/data -e CHORDLAB_MODEL_PATH=/srv/model-configs \
    --entrypoint python "chordlab-backend:$new" -c 'from app.main import VERSION, chord_engines; from app.btc_onnx import load_model; assert VERSION=="0.2.13" and "multiview" in chord_engines(); load_model("btc-large"); load_model.cache_clear(); load_model("btc-cl-int8")'
fi
idle
cmp -s .env "$work/previous/.env"
switched=1
mv "$work/tagged" .env
activate
check_release "$to"
if [[ $mode == deploy ]]; then
  echo "$work" > "$work/active"
  mv "$work/active" backups/samples-v0213-active
fi
trap - EXIT INT TERM HUP
echo "CHORDLAB_OK $to"
