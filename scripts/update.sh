#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
ready
[[ $# -eq 1 ]] || die "Usage: bash scripts/update.sh GIT_COMMIT_OR_TAG"
command -v git >/dev/null || die "Updates require a Git checkout"
[[ -z "$(git status --porcelain)" ]] || die "Commit the working tree before deploying"
revision="$(git rev-parse --verify --end-of-options "$1^{commit}")" || die "Unknown revision. Fetch it before updating."
current="$(git rev-parse HEAD)"
bash scripts/backup.sh
printf '%s\n' "$current" > .local-previous-release
git switch --detach "$revision"
bash scripts/deploy.sh
