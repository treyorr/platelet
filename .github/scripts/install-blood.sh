#!/bin/sh
# Installs the pinned Blood into the directory given, which then holds `blood` and its std-store. On Windows, where it runs in Git Bash,
# it is `bin/blood.exe`.
# The checksums are those of SHA256SUMS.txt of the release, so that a changed download is refused.
set -eu
version=0.0.24
dir=$1
case "$(uname -s) $(uname -m)" in
    "Darwin arm64") host=macos-arm64 sum=092cfc0b1a1b47b59e237d0ccf419a0c39ccc57e2f88b348fea947490574fac7 ;;
    "Linux x86_64") host=linux-x86_64 sum=e17a873659d8efbc8b772a50fdfda5d4caa34918f03d69b7bbc519028aceda94 ;;
    "Linux aarch64") host=linux-arm64 sum=668b100fa33ad18a6ecd06977bf758c0c24eccdcdf2ea8f813d37d83c7f483d9 ;;
    MINGW*" x86_64" | MSYS*" x86_64") host=windows-x86_64 sum=4ccd1918b849cb54553112a2b00e8241a4e9b2b5f195dd6adef20937a86e1ab2 ;;
    *) echo "no Blood $version for $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac
case $host in
    windows-*) blood=$dir/bin/blood.exe archive=zip ;;
    *) blood=$dir/blood archive=tar.gz ;;
esac
if [ -x "$blood" ] && "$blood" --version | grep -q "^blood $version "; then exit 0; fi
tmp=$(mktemp -d)
curl -fsSL --retry 3 "https://github.com/anomalyco/blood/releases/download/v$version/blood-$version-$host.$archive" -o "$tmp/blood.$archive"
if command -v sha256sum >/dev/null; then check=sha256sum; else check="shasum -a 256"; fi
echo "$sum  $tmp/blood.$archive" | $check -c -
mkdir -p "$dir"
# Git Bash has no unzip, and its tar reads no zip. Windows has a tar that does.
if [ $archive = zip ]; then tar="$SYSTEMROOT\\System32\\tar.exe"; else tar=tar; fi
"$tar" -xf "$tmp/blood.$archive" -C "$dir"
rm -rf "$tmp"
"$blood" --version
