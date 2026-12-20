#!/usr/bin/env bash
# Upgrade a v0.2.15 installation, or roll back the new release without restoring user data.
set -Eeuo pipefail
cd /opt/chordlab
umask 077
unset CHORDLAB_TAG
old=v0.2.15
new=v0.2.16
commit=b1adceeaeb60e5ad2218bcea3acfdefd461bef1a
files=(backend/Dockerfile backend/app/btc_onnx.py backend/app/contracts.py backend/app/main.py backend/app/media_api.py backend/app/worker.py frontend/src/main.jsx frontend/src/studio-tools.jsx frontend/src/video.jsx)
assets=(backend/app/engine_policy.py)
mkdir -p backups
exec 9>backups/release.lock
flock -n 9 || { echo "Another release is running" >&2; exit 1; }
work=$(mktemp -d backups/engines-v0216-XXXXXX)
echo "Release directory: $work"
mkdir "$work/next" "$work/previous"
cat > "$work/old.sha256" <<'OLD'
5d9c54399283b6d4a1e31ff8c84d72c1ec039c9171a738cab7a1138bef7bcda5  backend/Dockerfile
ba6dce1dc87459563168797bd72f95340789a172dd04508b797eb271d878a3c5  backend/app/btc_onnx.py
2e9182dc5ec6bd94e502c02c3c9d00d5ff3d538d643ec942f99b9d40bdea32b6  backend/app/contracts.py
1a470dfce14754caa1d8d717db403d138bd495cd3559d321220a1c594774b802  backend/app/main.py
ad5f9a6441c626b24cdd3497e8a01faeaf972a6428136a9c7621c74a5ec5f525  backend/app/media_api.py
87eeffdff92cf5a25b863fea89d68888987e9852b384197a62ba6994abb705a6  backend/app/worker.py
a97f2d9b1bfc0f5a34ccb845980dadc200ac13339d88b82d8587cf666f81e54e  frontend/src/main.jsx
541a6e8b58e6db7a162b47c54a10d370ae3be5dc5aa6737729048e1444998695  frontend/src/studio-tools.jsx
a74eaf2c6172208416ef3d44eaa078e49d5391251422f1806d85c0ca4ed7ed6c  frontend/src/video.jsx
OLD
cat > "$work/new.sha256" <<'NEW'
1b769c61af30a8204b202b66fd8ec112bbfa8cac64c418fd09727eb278f9e06d  backend/Dockerfile
d26f469b1416b85c73ad8a676eeebe17f2a77abe1e95cc7f56d773e0c155d6e7  backend/app/btc_onnx.py
2f4afd6f76bd62cef51ee36eabd4701ce16461994acc792305368c2f75fe273b  backend/app/contracts.py
1180c6da28b33d33bea5be522072f1e47191e291de01fa18b966be60bc05f85f  backend/app/main.py
71b174c4e565cf36b11152263ac3a4bf458ff587fe76b220b9dacd403401c2fc  backend/app/media_api.py
c9aed11375cc253bb89e566cbb717b437b036af93cf4a40205ffdc2cffc18e4d  backend/app/worker.py
ba311b3f4ad35b7901516fd014ce61614c767587c101c71e516235a94577e9b4  frontend/src/main.jsx
b0f53abe51d98aee300d4a4e63e9163adc27bfa3d6847ccdb4fbf70146e6c217  frontend/src/studio-tools.jsx
5a69360e12baf78d3f59033144f2fe5e3c7e4592424389fb93307e53c1bd21e6  frontend/src/video.jsx
522594d62c7eacc236b80a2b5e186c44f6a806ebbeaa39077c2f44f9a706d814  backend/app/engine_policy.py
NEW

verify() {
  local expected file digest
  while read -r expected file; do
    digest=$(tr -d '\r' < "$file" | sha256sum)
    if [[ ${digest%% *} != "$expected" ]]; then
      echo "Unexpected source: $file" >&2
      return 1
    fi
  done < "$1"
}

idle() {
  timeout -k 5 35 docker compose exec -T api python -c '
from app.db import Job, engine, Session, select
with Session(engine) as db:
    if db.scalar(select(Job.id).where(Job.state.in_(["queued", "running"])).limit(1)):
        raise SystemExit("Analysis queue busy. Retry once idle.")'
}

activate() {
  local svc
  for svc in worker api web; do
    echo "Activating $svc"
    timeout -k 10 95 docker compose --progress plain up -d --no-deps --no-build --force-recreate "$svc"
  done
  echo "Waiting for service health"
  timeout -k 10 165 docker compose --progress plain up -d --no-deps --no-build --wait --wait-timeout 150 api worker web
}

check_release() {
  local health caps
  health=$(timeout -k 5 40 bash scripts/healthcheck.sh)
  echo "$health"
  grep -Fq "\"version\":\"${1#v}\"" <<< "$health"
  caps=$(timeout -k 5 35 docker compose exec -T web wget -qO- http://127.0.0.1:8080/api/v1/system/capabilities)
  if [[ $1 == "$new" ]]; then
    grep -Fq '"chord_engine":"btc-ismir19-btc-cl-int8-multiview-v1"' <<< "$caps"
    grep -Fq '"default_chord_engine":"multiview"' <<< "$caps"
    grep -Fq '"chord_engines":["multiview","electronic","electronic-short"]' <<< "$caps"
    timeout -k 5 35 docker compose exec -T web sh -c '
      cd /usr/share/nginx/html/assets &&
      grep -Fq "Multi-window fusion (default)" index-*.js &&
      grep -q "Chord navigation" index-*.js &&
      grep -q "Search public tracks" index-*.js &&
      grep -q "local-player" index-*.css &&
      grep -q "blob:" /etc/nginx/conf.d/default.conf &&
      grep -q "Preview without seeking" index-*.js &&
      test -s piano-*.mp3 && test -s guitar-*.mp3'
  else
    grep -Fq '"chord_engine":"btc-ismir19-btc-cl-int8-multiview-v1"' <<< "$caps"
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
  previous=$(cat backups/engines-v0216-active)
  [[ $previous =~ ^backups/engines-v0216-[a-zA-Z0-9]{6}$ ]]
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
  local failed_line=$1
  trap - EXIT INT TERM HUP
  echo "Release failed at line $failed_line, restoring $from" >&2
  for file in "${files[@]}"; do cp -p "$work/previous/$file" "$file"; done
  if (( switched )); then
    cp -p "$work/previous/.env" .env
    activate
    check_release "$from"
  fi
  exit 1
}
trap 'restore "$LINENO"' EXIT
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
  CHORDLAB_TAG="$new" timeout -k 10 480 docker compose --progress plain build api web
  timeout -k 10 90 docker run --rm --network none --memory=420m --cpus=1 -e CHORDLAB_DATA=/data -e CHORDLAB_MODEL_PATH=/srv/model-configs \
    --entrypoint python "chordlab-backend:$new" -c 'from app.main import VERSION, chord_engines; from app.btc_onnx import load_model; assert VERSION=="0.2.16" and chord_engines()==["multiview","electronic","electronic-short"]; from app.contracts import Options; assert Options().engine==Options(engine="classic").engine=="multiview"; load_model("btc-large"); load_model.cache_clear(); load_model("btc-cl-int8")'
fi
idle
cmp -s .env "$work/previous/.env"
switched=1
mv "$work/tagged" .env
activate
check_release "$to"
if [[ $mode == deploy ]]; then
  echo "$work" > "$work/active"
  mv "$work/active" backups/engines-v0216-active
fi
trap - EXIT INT TERM HUP
echo "CHORDLAB_OK $to"
