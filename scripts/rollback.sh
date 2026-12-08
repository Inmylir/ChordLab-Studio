#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
ready
[[ -s .local-previous-release ]] || die "No previous release was recorded"
old="$(cat .local-previous-release)"
[[ "$old" =~ ^[0-9a-f]{40}$ ]] || die "Invalid previous Git revision"
[[ -z "$(git status --porcelain)" ]] || die "Commit working tree changes before rollback"
git switch --detach "$old"
bash scripts/deploy.sh
