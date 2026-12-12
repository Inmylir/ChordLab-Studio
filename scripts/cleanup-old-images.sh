#!/usr/bin/env bash
# Preview by default. Only remove older, unreferenced ChordLab application tags.
source "$(dirname -- "$0")/common.sh"
ready
[[ $# == 0 || ( $# == 1 && $1 == --apply ) ]] || die "Usage: bash scripts/cleanup-old-images.sh [--apply]"
current=$(sed -n 's/^CHORDLAB_TAG=//p' .env)
[[ $current =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "Expected one semantic release tag"
services=$(compose ps --status running --services)
for service in api worker web; do
  grep -Fxq "$service" <<< "$services" || die "$service is not running"
  instance=$(compose ps -q "$service")
  image=$(docker inspect -f '{{.Config.Image}}' "$instance")
  expected=chordlab-backend
  if [[ $service == web ]]; then expected=chordlab-web; fi
  [[ $image == "$expected:$current" ]] || die "Unexpected running image for $service"
done

images=$(docker image ls --format '{{.Repository}}:{{.Tag}}')
containers=$(docker ps -aq)
[[ -n $containers ]] || die "Cannot determine container image references"
# Include stopped containers. Avoid a global prune and do not remove parent images.
used=$(docker inspect -f '{{.Image}}' $containers)
paired=$(awk -F: '$1~/^chordlab-(backend|web)$/ && $2~/^v[0-9]+\.[0-9]+\.[0-9]+$/ {print $2}' <<< "$images" |
  sort -V | uniq -d | awk -v current="$current" '$0==current {exit} {print}' | tail -1)
[[ -n $paired ]] || die "No complete previous backend/web release to retain"
for repository in chordlab-backend chordlab-web; do
  versions=$(awk -F: -v repo="$repository" '$1==repo && $2~/^v[0-9]+\.[0-9]+\.[0-9]+$/ {print $2}' <<< "$images" | sort -Vu)
  older=$(awk -v current="$current" '$0==current {exit} {print}' <<< "$versions")
  grep -Fxq "$current" <<< "$versions" || die "Missing running tag for $repository"
  [[ -n $older ]] || continue
  rollback=$(tail -1 <<< "$older")
  printf 'Keeping %s %s and %s\n' "$repository" "$current" "$rollback"
  while read -r version; do
    [[ $version != "$rollback" && $version != "$paired" ]] || continue
    tag="$repository:$version"
    id=$(docker image inspect -f '{{.Id}}' "$tag")
    if grep -Fxq "$id" <<< "$used"; then continue; fi
    printf 'Unused old release %s\n' "$tag"
    if [[ ${1:-} == --apply ]]; then
      [[ $(docker image inspect -f '{{.Id}}' "$tag") == "$id" ]] || die "Image changed during cleanup"
      docker image rm --no-prune "$tag"
    fi
  done <<< "$older"
done
