#!/usr/bin/env bash
set -euo pipefail
# Pinned Bash Line Editor distribution, including upstream license and docs.
archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
curl -fsSL https://github.com/akinomyoga/ble.sh/releases/download/v0.4.0-devel3/ble-0.4.0-devel3-2.tar.xz -o "$archive"
echo "bdcdcfff216495403adf82a701fe41675f64b64644dc77caabd3e015871ebd61  $archive" | sha256sum -c -
mkdir -p runtime/ble
tar -xJf "$archive" -C runtime/ble --strip-components=1
