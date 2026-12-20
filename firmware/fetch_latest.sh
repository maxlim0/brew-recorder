#!/bin/sh
# Fetch current BOOKOO scale firmware (Nordic DFU zips) + release notes from the vendor CDN.
# Plain anonymous GETs only. Saves into ./new/<UTC date>/ ; never overwrites.
set -eu
CDN=https://mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.cdn.bspapp.com
API=https://fc-mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.next.bspapp.com/getDeviceVersionData
OUT="$(dirname "$0")/new/$(date -u +%Y-%m-%d)"
mkdir -p "$OUT"
for p in \
  scale_ultra_device_version/latest/bk_scale_ultra_dfu_application.zip \
  scale_ultra_device_version/beta/bk_scale_ultra_dfu_application.zip \
  scale_device_version/latest/bk_scale_dfu_application.zip \
  scale_device_version/beta/bk_scale_dfu_application.zip; do
  f="$OUT/$(echo "$p" | tr / _)"
  [ -e "$f" ] && { echo "exists: $f"; continue; }
  curl -fsS -D "$f.http-headers.txt" -o "$f" "$CDN/$p"
done
curl -fsS "$API?device=weight_ultra_scale" -o "$OUT/getDeviceVersionData_weight_ultra_scale.json"
curl -fsS "$API?device=weight" -o "$OUT/getDeviceVersionData_weight.json"
cd "$OUT" && shasum -a 256 *.zip
# Version: the .bin contains a string like "v4.0.5.1215-748ce9d":
for z in *.zip; do printf '%s: ' "$z"; unzip -p "$z" '*.bin' | strings -n 5 | grep -m1 -E '^v[0-9]+\.[0-9]+\.[0-9]+'; done
