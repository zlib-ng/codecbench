#!/bin/bash
# rattle_kit.sh RATTLE KIT VARIANT
#
# Builds the C exports in rattle/ over one variant of Rattle's examples/zlib, in the Rattle checkout
# RATTLE, checks them with rattle/probe.c, and copies what CMake links into KIT:
#
#   exports.o  the exports' names, which the image links
#   foreign.a  the Rust code that the image needs beside them
#   codec.rts  the variant's code at O3 over the whole program, which `rattle link` joins to the image
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
rattle=$(cd "$1" && pwd)/rattle
kit=$2
variant=$3
bazel=${BAZEL:-bazel}
package=examples/zlib/codecbench
target=//$package

mkdir -p "$kit" "$rattle/$package/src"
cp "$here"/rattle/BUILD.bazel "$here"/rattle/probe.c "$rattle/$package"
cp "$here"/rattle/src/lib.rt "$rattle/$package/src"
cd "$rattle"

options=(--define=variant="$variant")
"$bazel" build "${options[@]}" "$target:probe" "$target:exports"

# The assembly variant runs only with these AVX-512 extensions, so elsewhere it builds unchecked
runs_here() {
  [ "$variant" != assembly ] && return 0
  for flag in avx512vl avx512vbmi avx512_vbmi2 avx512_vnni avx512_vpopcntdq; do
    grep -qw "$flag" /proc/cpuinfo || return 1
  done
}
if runs_here; then
  "bazel-bin/$package/probe" > /dev/null
else
  echo "Not checking the $variant variant, this processor can't run it" >&2
fi

# The files of a target, as cquery names them
files() { "$bazel" cquery "${options[@]}" --output=files "$1" 2> /dev/null; }

# The code that `rattle link` joined to the probe
mapfile -t joined < <("$bazel" aquery "${options[@]}" --output=jsonproto "$target:probe" 2> /dev/null |
  jq -r '.actions[] | select(.mnemonic == "RattleLink") | .arguments[-1]')
[ "${#joined[@]}" = 1 ] && [ -f "${joined[0]}" ] ||
  { echo "expected one file in the probe's join, got: ${joined[*]}" >&2; exit 1; }

cp -f "$(files "$target:exports.imports" | grep '\.o$')" "$kit/exports.o"
cp -f "$(files "$target:exports_foreign_code" | grep '\.a$')" "$kit/foreign.a"
cp -f "${joined[0]}" "$kit/codec.rts"
