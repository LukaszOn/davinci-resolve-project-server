#!/bin/bash
set -euo pipefail
umask 077
target=/wal-archive/$2
if [[ -f "$target" ]]; then
    cmp -s "$1" "$target"
    sync -f "$target"
    exit 0
fi
temp=$(mktemp /wal-archive/.wal.XXXXXXXX)
trap 'rm -f -- "$temp"' EXIT
cp "$1" "$temp"
sync -f "$temp"
ln "$temp" "$target"
sync -f "$target"
