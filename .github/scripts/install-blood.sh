#!/bin/sh
# Installs the pinned Blood into the directory given, which then holds `blood` and its std-store.
# The checksums are those of SHA256SUMS.txt of the release, so that a changed download is refused.
set -eu
version=0.0.23
dir=$1
case "$(uname -s) $(uname -m)" in
    "Darwin arm64") host=macos-arm64 sum=f211878a859e2c230a952092a10b07979783afc18d68ab321f4ea927c3e34355 ;;
    "Linux x86_64") host=linux-x86_64 sum=22bc7b4896607dfc0d69dab91db54416b94367b81646e77d12054f682866ec9a ;;
    "Linux aarch64") host=linux-arm64 sum=d91624e00ac7560d213b17b6e0e44bd147710971a15a4fbd6985bf6efb506d7e ;;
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
