#!/usr/bin/env bash
# Cuts a release: bumps the version, tags it and pushes. The tag starts
# .github/workflows/release.yml, which builds Linux, macOS and Windows installers
# on GitHub's machines and attaches them to a draft release. Review the draft on
# GitHub and press Publish.
#   npm run release              0.1.0 -> 0.1.1
#   npm run release -- minor     0.1.0 -> 0.2.0
#   npm run release -- 1.0.0     an exact version
set -euo pipefail
cd "$(dirname "$0")/.."
bump="${1:-patch}"

if [[ -n $(git status --porcelain) ]]; then
    echo "Commit or stash your changes first." >&2
    exit 1
fi
branch=$(git rev-parse --abbrev-ref HEAD)
if [[ $branch != master ]]; then
    echo "Releases are cut from master (you are on $branch)." >&2
    exit 1
fi
git pull --ff-only origin master

# Fail here rather than on three CI machines.
npx vite build >/dev/null

tag=$(npm version "$bump" -m "Release %s")
git push origin master "$tag"

repo=$(git remote get-url origin | sed -E 's#(git@github.com:|https://github.com/)##; s#\.git$##')
echo
echo "Pushed $tag. Builds take about 15 minutes:"
echo "  https://github.com/$repo/actions"
echo "Then review and publish the draft:"
echo "  https://github.com/$repo/releases"
