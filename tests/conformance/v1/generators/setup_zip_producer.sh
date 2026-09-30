#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "$0")/../../../.." && pwd)"
destination="$repo_root/.cache/corpus-producer/zlib-ng-2.3.3"
build_dir="$(mktemp -d)"
trap 'rm -rf "$build_dir"' EXIT

curl --fail --location --silent --show-error \
  https://github.com/zlib-ng/zlib-ng/archive/refs/tags/2.3.3.tar.gz \
  --output "$build_dir/source.tar.gz"
cd "$build_dir"
echo 'f9c65aa9c852eb8255b636fd9f07ce1c406f061ec19a2e7d508b318ca0c907d1  source.tar.gz' \
  | sha256sum --check
tar -xzf source.tar.gz
cd zlib-ng-2.3.3

# Homebrew's reviewed producer disables the additional deflate strategies.
./configure --static --without-new-strategies
make -j2 libz-ng.a
cc -O2 -I. -Itest test/minideflate.c libz-ng.a -o minideflate
mkdir -p "$destination"
install -m 755 minideflate "$destination/minideflate"
