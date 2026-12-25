#!/bin/sh
# Installs the pinned Blood into the directory given, which then holds `blood` and its std-store.
# The checksums are those of SHA256SUMS.txt of the release, so that a changed download is refused.
set -eu
version=0.0.22
dir=$1
case "$(uname -s) $(uname -m)" in
    "Darwin arm64") host=macos-arm64 sum=c25990eff1787df0a1be04a66173f5f46c32d0c9c90766ec3b28a70d6f17d5c4 ;;
    "Linux x86_64") host=linux-x86_64 sum=f2189452575967f00d754e8a9c67dc6a915f9d8e8110b65514dcf52547e20b7b ;;
    "Linux aarch64") host=linux-arm64 sum=2a40114ff137097ea3910351f8859762712af567d5d4387ccf92ed15071da468 ;;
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
