#!/bin/sh
# Installs the pinned Blood into the directory given, which then holds `blood` and its std-store.
# The checksums are those of SHA256SUMS.txt of the release, so that a changed download is refused.
set -eu
version=0.0.24
dir=$1
case "$(uname -s) $(uname -m)" in
    "Darwin arm64") host=macos-arm64 sum=092cfc0b1a1b47b59e237d0ccf419a0c39ccc57e2f88b348fea947490574fac7 ;;
    "Linux x86_64") host=linux-x86_64 sum=e17a873659d8efbc8b772a50fdfda5d4caa34918f03d69b7bbc519028aceda94 ;;
    "Linux aarch64") host=linux-arm64 sum=668b100fa33ad18a6ecd06977bf758c0c24eccdcdf2ea8f813d37d83c7f483d9 ;;
    *) echo "no Blood $version for $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac
if [ -x "$dir/blood" ] && "$dir/blood" --version | grep -q "^blood $version "; then exit 0; fi
tmp=$(mktemp -d)
curl -fsSL --retry 3 "https://github.com/anomalyco/blood/releases/download/v$version/blood-$version-$host.tar.gz" -o "$tmp/blood.tar.gz"
if command -v sha256sum >/dev/null; then check=sha256sum; else check="shasum -a 256"; fi
echo "$sum  $tmp/blood.tar.gz" | $check -c -
mkdir -p "$dir"
tar -xzf "$tmp/blood.tar.gz" -C "$dir"
rm -rf "$tmp"
"$dir/blood" --version
