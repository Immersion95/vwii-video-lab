#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${ZIG:=zig}"
build="${1:-../Compiled}"
mkdir -p "$build"
flags=(-target powerpc-freestanding-eabi -mcpu=750 -Oz -ffreestanding -fno-builtin -fno-stack-protector -fno-unwind-tables -fno-asynchronous-unwind-tables -fno-pic -fno-vectorize -fno-slp-vectorize)
"$ZIG" cc "${flags[@]}" -c apply.c -o "$build/apply.o"
"$ZIG" cc "${flags[@]}" -c hook.S -o "$build/hook.o"
for v in 608 609 610; do
  case "$v" in
    608) original=0x815671bc ;;
    609) original=0x8153e27c ;;
    610) original=0x8153e378 ;;
  esac
  sed "s/@ORIGINAL_WAIT@/$original/" payload.ld.in > "$build/payload_$v.ld"
  "$ZIG" cc -target powerpc-freestanding-eabi -mcpu=750 -nostdlib -Wl,-T,"$build/payload_$v.ld" -Wl,--gc-sections -Wl,-e,hook "$build/hook.o" "$build/apply.o" -o "$build/payload_$v.elf"
done
