#!/usr/bin/env bash
# Upgrade a v0.2.13 installation, or roll back the new release without restoring user data.
set -Eeuo pipefail
cd /opt/chordlab
umask 077
unset CHORDLAB_TAG
old=v0.2.13
new=v0.2.14
commit=a882beddf1b9badf31ab8ea1f52259e03d580317
files=(backend/app/main.py backend/app/worker.py frontend/src/fingering.jsx frontend/src/main.jsx frontend/src/timeline.jsx frontend/src/workspace.jsx)
assets=(frontend/src/guitar.js)
mkdir -p backups
exec 9>backups/release.lock
flock -n 9 || { echo "Another release is running" >&2; exit 1; }
work=$(mktemp -d backups/barres-v0214-XXXXXX)
echo "Release directory: $work"
mkdir "$work/next" "$work/previous"
cat > "$work/old.sha256" <<'OLD'
e218d78cfcaec2c48551685b05646aaae3dac931621165d94b5da2abaa61f784  backend/app/main.py
39e2829dff8f13798cad0882ee024e4ed2d608ff5d94801fa4e7509c128182a2  backend/app/worker.py
e97bacbfc2a20049941b342e8f1597603b94ccd7758ab3c8db198357722ab3cb  frontend/src/fingering.jsx
66b0b6acd2457a4b5a8c08f29defa2b4e25fecf01b4c4491818f77b217e699c5  frontend/src/main.jsx
6916fdc71ddc869f1aa1e29abcd4a5b129d6d8da459e7b5cedd1a97a1537e74b  frontend/src/timeline.jsx
384bde5f7e6448c81769e53263fc1bb419e94fa71558f9608d21c547cc76bb2a  frontend/src/workspace.jsx
OLD
cat > "$work/new.sha256" <<'NEW'
7ad82868e7ab12ca758688821f31a321e22f54440825a845270d67c296daa75b  backend/app/main.py
87eeffdff92cf5a25b863fea89d68888987e9852b384197a62ba6994abb705a6  backend/app/worker.py
0f85a66afc568fdb0d6c78e1c02f4398b38d5d865000ef7844199958b80657c4  frontend/src/fingering.jsx
f7ac9a3fe7027189039a8ca43560bc11f16208d605b928f25bed1713885f2d8a  frontend/src/main.jsx
a2daa0206b5703499b9fc85eaab98f99af63cedd7c171a8893d27d876a061d79  frontend/src/timeline.jsx
e19e913874218a8ac3cbcf9facb5a4ee54ccbcd74cba4b5eadd83e219c647e08  frontend/src/workspace.jsx
2b6aead7a98ea5b75aca451e1e045012a554d85ccc2e8fd02fa7a557de3e03ab  frontend/src/guitar.js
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
  docker compose exec -T api python -c '
from app.db import Job, engine, Session, select
with Session(engine) as db:
    if db.scalar(select(Job.id).where(Job.state.in_(["queued", "running"])).limit(1)):
        raise SystemExit("Analysis queue busy. Retry once idle.")'
}

activate() {
  docker compose up -d --no-deps --no-build api worker
  docker compose up -d --no-deps --no-build --force-recreate web
  docker compose up -d --no-deps --no-build --wait --wait-timeout 150 api worker web
}

check_release() {
  local health caps
  health=$(bash scripts/healthcheck.sh)
  echo "$health"
  grep -Fq "\"version\":\"${1#v}\"" <<< "$health"
  caps=$(docker compose exec -T web wget -qO- http://127.0.0.1:8080/api/v1/system/capabilities)
  if [[ $1 == "$new" ]]; then
    grep -Fq '"chord_engine":"btc-ismir19-btc-cl-int8-multiview-v1"' <<< "$caps"
    docker compose exec -T web sh -c '
      cd /usr/share/nginx/html/assets &&
      grep -q data-barre index-*.js &&
      grep -q "Preview without seeking" index-*.js &&
      test -s piano-*.mp3 && test -s guitar-*.mp3'
  else
    grep -Fq '"chord_engine":"btc-ismir19-btc-cl-int8-fusion"' <<< "$caps"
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
  previous=$(cat backups/barres-v0214-active)
  [[ $previous =~ ^backups/barres-v0214-[a-zA-Z0-9]{6}$ ]]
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
    --entrypoint python "chordlab-backend:$new" -c 'from app.main import VERSION, chord_engines; from app.btc_onnx import load_model; assert VERSION=="0.2.14" and "multiview" in chord_engines(); load_model("btc-large"); load_model.cache_clear(); load_model("btc-cl-int8")'
fi
idle
cmp -s .env "$work/previous/.env"
switched=1
mv "$work/tagged" .env
activate
check_release "$to"
if [[ $mode == deploy ]]; then
  echo "$work" > "$work/active"
  mv "$work/active" backups/barres-v0214-active
fi
trap - EXIT INT TERM HUP
echo "CHORDLAB_OK $to"
