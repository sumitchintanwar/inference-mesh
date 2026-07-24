#!/usr/bin/env bash
set -euo pipefail

# tag-release.sh — bump version, tag, and push
#
# Usage:
#   ./scripts/tag-release.sh patch   # 1.0.0 → 1.0.1
#   ./scripts/tag-release.sh minor   # 1.0.1 → 1.1.0
#   ./scripts/tag-release.sh major   # 1.1.0 → 2.0.0
#   ./scripts/tag-release.sh 1.2.3   # explicit version

VERSION_FILE="VERSION"
REMOTE="${REMOTE:-origin}"
BRANCH="${BRANCH:-main}"

if [ $# -lt 1 ]; then
    echo "Usage: $0 <patch|minor|major|version>"
    exit 1
fi

current=$(cat "$VERSION_FILE" | tr -d '[:space:]')
echo "Current version: $current"

case "$1" in
    patch)
        new=$(echo "$current" | awk -F. '{printf "%d.%d.%d", $1, $2, $3+1}')
        ;;
    minor)
        new=$(echo "$current" | awk -F. '{printf "%d.%d.0", $1, $2+1, $3}')
        ;;
    major)
        new=$(echo "$current" | awk -F. '{printf "%d.0.0", $1+1, $2, $3}')
        ;;
    *)
        new="$1"
        ;;
esac

echo "New version: $new"

# Update VERSION file
echo "$new" > "$VERSION_FILE"

# Commit
git add "$VERSION_FILE"
git commit -m "chore: bump version to $new"

# Tag
git tag -a "v$new" -m "Release v$new"

# Push
git push "$REMOTE" "$BRANCH"
git push "$REMOTE" "v$new"

echo "Released v$new"
