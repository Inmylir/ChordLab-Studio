#!/usr/bin/env bash
# Upgrade a v0.2.14 installation, or roll back the new release without restoring user data.
set -Eeuo pipefail
cd /opt/chordlab
umask 077
unset CHORDLAB_TAG
old=v0.2.14
new=v0.2.15
commit=8043ef4af6e98c6034b061b9f8002b17b5ad89f0
files=(backend/app/main.py backend/app/media_api.py deployment/nginx/default.conf frontend/src/details.jsx frontend/src/main.jsx frontend/src/public.jsx frontend/src/timeline.jsx frontend/src/transport.js frontend/src/workspace.jsx)
assets=(frontend/src/studio-tools.jsx frontend/src/studio.css)
mkdir -p backups
exec 9>backups/release.lock
# Recovery is opt-in. The operator supplies the exact process chain from
# /proc after checking the old version is back online. Never unlink a lock.
holds_lock() {
  local fd
  for fd in /proc/"$1"/fd/*; do
    if [[ $fd -ef backups/release.lock ]]; then return 0; fi
  done
  return 1
}

recover_client() {
  local parent=$1 cli=$2 plugin=$3 p svc expected line
  for p in "$parent" "$cli" "$plugin"; do
    [[ $p =~ ^[1-9][0-9]+$ ]] || return 1
    [[ /proc/$p/cwd -ef . ]]
    holds_lock "$p" || return 1
  done
  [[ $(ps -o ppid= -p "$parent" | tr -d ' ') == 1 ]]
  [[ $(ps -o ppid= -p "$cli" | tr -d ' ') == "$parent" ]]
  [[ $(ps -o ppid= -p "$plugin" | tr -d ' ') == "$cli" ]]
  [[ $(cat "/proc/$plugin/comm") == docker-compose ]]
  [[ $(ps -o etimes= -p "$plugin") -ge 180 ]]
  [[ $(tr '\0' ' ' < "/proc/$parent/cmdline") == "bash scripts/release-0.2.15.sh deploy " ]]
  line=$(tr '\0' ' ' < "/proc/$cli/cmdline")
  case "$line" in
    "docker compose up -d --no-deps --no-build api worker " | \
    "docker compose up -d --no-deps --no-build --force-recreate web " | \
    "docker compose up -d --no-deps --no-build --wait --wait-timeout 150 api worker web " | \
    "docker compose exec -T web wget -qO- http://127.0.0.1:8080/api/v1/system/capabilities " |     "docker compose ps " | "docker compose -f /opt/chordlab/docker-compose.yml ps ") ;;
    *) echo "Unrecognized Compose invocation. Leaving it alone." >&2; return 1;;
  esac
  grep -Fxq "CHORDLAB_TAG=$old" .env
  for svc in api worker web; do
    expected="chordlab-backend:$old"
    if [[ $svc == web ]]; then expected="chordlab-web:$old"; fi
    [[ $(timeout 10 docker inspect --format '{{.Config.Image}} {{.State.Health.Status}}' "chordlab-$svc-1") == "$expected healthy" ]]
  done
  holds_lock "$plugin"
  [[ $(cat "/proc/$plugin/comm") == docker-compose ]]
  echo "Interrupting orphaned release client $plugin only"
  kill -TERM "$plugin"
  if ! flock -w 20 9; then
    echo "Lock still held. No deployment attempted." >&2
    return 1
  fi
}

if [[ ${1:-} == resume && $# == 4 ]]; then
  if ! flock -n 9; then
    echo "Checking orphaned client identifiers and rollback health"
    trap 'echo "Recovery guard failed on line $LINENO" >&2' ERR
    set -E
    recover_client "$2" "$3" "$4"
    trap - ERR
  fi
  set -- deploy
else
  flock -n 9 || { echo "Another release is running" >&2; exit 1; }
fi
work=$(mktemp -d backups/studio-v0215-XXXXXX)
echo "Release directory: $work"
mkdir "$work/next" "$work/previous"
cat > "$work/old.sha256" <<'OLD'
7ad82868e7ab12ca758688821f31a321e22f54440825a845270d67c296daa75b  backend/app/main.py
ed14519c4e00ff7c9f0668e435224de2e4707fb8488246337c45740c65afe88c  backend/app/media_api.py
586f3976f82b37bd23a9ad4bb5f34767007610f731f338da176f6c1d3f76e8a3  deployment/nginx/default.conf
9e7a081a4c1e7dd770b47933088e195ce106badf06d6cb97adebf8a95c43a085  frontend/src/details.jsx
f7ac9a3fe7027189039a8ca43560bc11f16208d605b928f25bed1713885f2d8a  frontend/src/main.jsx
ccaf722759eae2a1e91ec1423762497f821082c6396710a26a935474a0179500  frontend/src/public.jsx
a2daa0206b5703499b9fc85eaab98f99af63cedd7c171a8893d27d876a061d79  frontend/src/timeline.jsx
8b8572ece7c9a32db05d75fd28209ae8c5b66ee98b5931cf38a1cdf4638a631f  frontend/src/transport.js
e19e913874218a8ac3cbcf9facb5a4ee54ccbcd74cba4b5eadd83e219c647e08  frontend/src/workspace.jsx
OLD
cat > "$work/new.sha256" <<'NEW'
1a470dfce14754caa1d8d717db403d138bd495cd3559d321220a1c594774b802  backend/app/main.py
ad5f9a6441c626b24cdd3497e8a01faeaf972a6428136a9c7621c74a5ec5f525  backend/app/media_api.py
eff85a1b2e01a2ed7fe7da83b98b08c434fccce71261dc45237df56d15773e96  deployment/nginx/default.conf
95fe89e663c3059b9e19c8624c77bcb82aca604fbf8711c438284604ef4e06cc  frontend/src/details.jsx
a97f2d9b1bfc0f5a34ccb845980dadc200ac13339d88b82d8587cf666f81e54e  frontend/src/main.jsx
1332e85078fe0450d6ee85889444542bee7bfb86919050a2b02143d470e42ca3  frontend/src/public.jsx
1b274bc5390abf65d51ce68cc9821781706bd9f3472d2055c5402305daba335f  frontend/src/timeline.jsx
643a3aa09d3191414d4d9bf33846a242cab8c2c64223c2cede7ff7fb1b42feb6  frontend/src/transport.js
c2cb498f6ef932af6193b27a6de9bb904a1b03af1443e2287c83e83764b781df  frontend/src/workspace.jsx
541a6e8b58e6db7a162b47c54a10d370ae3be5dc5aa6737729048e1444998695  frontend/src/studio-tools.jsx
8860eb8ae5713694548bc23839b658f8c8862807757203cc4915549cad11859f  frontend/src/studio.css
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
    timeout -k 5 35 docker compose exec -T web sh -c '
      cd /usr/share/nginx/html/assets &&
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
  previous=$(cat backups/studio-v0215-active)
  [[ $previous =~ ^backups/studio-v0215-[a-zA-Z0-9]{6}$ ]]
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
  docker run --rm --network none --memory=420m --cpus=1 -e CHORDLAB_DATA=/data -e CHORDLAB_MODEL_PATH=/srv/model-configs \
    --entrypoint python "chordlab-backend:$new" -c 'from app.main import VERSION, chord_engines; from app.btc_onnx import load_model; assert VERSION=="0.2.15" and "multiview" in chord_engines(); load_model("btc-large"); load_model.cache_clear(); load_model("btc-cl-int8")'
fi
idle
cmp -s .env "$work/previous/.env"
switched=1
mv "$work/tagged" .env
activate
check_release "$to"
if [[ $mode == deploy ]]; then
  echo "$work" > "$work/active"
  mv "$work/active" backups/studio-v0215-active
fi
trap - EXIT INT TERM HUP
echo "CHORDLAB_OK $to"
