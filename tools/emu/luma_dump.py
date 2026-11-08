#!/usr/bin/env python3
"""Decode a Luma3DS ARM11 crash dump and resolve addresses to ELF symbols.

Luma3DS writes the dump described by ``ExceptionDumpHeader`` in
``k11_extension/include/fatalExceptionHandlers.h``:

    0x00  u32 magic[2]          0xDEADC0DE, 0xDEADCAFE
    0x08  u16 versionMinor, versionMajor
    0x0c  u16 processor, core
    0x10  u32 type              (exception class)
    0x14  u32 totalSize
    0x18  u32 registerDumpSize
    0x1c  u32 codeDumpSize
    0x20  u32 stackDumpSize
    0x24  u32 additionalDataSize
    0x28  register dump (23 words: r0-r12, sp, lr, pc, cpsr, ...)
    then  code dump, stack dump, additional data (process name + title id)

Usage:
    python tools/emu/luma_dump.py crash_dump_00000037.dmp fnvload.elf

The ELF is optional; without it the registers and raw stack words are still
printed.  The tool only reads local files.
"""

from __future__ import annotations

import argparse
import bisect
import os
import struct
import subprocess
import sys

HEADER = struct.Struct("<IIHHHHIIIIII")
MAGIC = (0xDEADC0DE, 0xDEADCAFE)

REG_NAMES = ["r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9",
             "r10", "r11", "r12", "sp", "lr", "pc", "cpsr"]

EXCEPTION_NAMES = {
    0: "undefined instruction",
    1: "prefetch abort",
    2: "data abort",
    3: "prefetch abort (?)",
    4: "data abort (?)",
}


def find_nm() -> str | None:
    for cand in ("arm-none-eabi-nm", "arm-none-eabi-nm.exe",
                 "C:/devkitPro/devkitARM/bin/arm-none-eabi-nm.exe",
                 "/opt/devkitpro/devkitARM/bin/arm-none-eabi-nm"):
        if os.path.sep in cand or (len(cand) > 2 and cand[1] == ":"):
            if os.path.isfile(cand):
                return cand
        else:
            from shutil import which
            found = which(cand)
            if found:
                return found
    return None


def load_symbols(elf: str) -> tuple[list[int], list[tuple[int, int, str]]]:
    nm = find_nm()
    if not nm:
        print("warning: arm-none-eabi-nm not found; symbols are not resolved",
              file=sys.stderr)
        return [], []
    out = subprocess.run([nm, "-S", "-n", "-C", elf], capture_output=True, text=True)
    if out.returncode != 0:
        print(f"warning: nm failed: {out.stderr.strip()}", file=sys.stderr)
        return [], []
    syms: list[tuple[int, int, str]] = []
    for line in out.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4:                 # address size type name
            try:
                addr = int(parts[0], 16)
                size = int(parts[1], 16)
            except ValueError:
                continue
            stype, name = parts[2], parts[3]
        elif len(parts) == 3:               # address type name (no size)
            try:
                addr = int(parts[0], 16)
            except ValueError:
                continue
            size, stype, name = 0, parts[1], parts[2]
        else:
            continue
        if stype in "TtWw":                 # functions only; data symbols add noise
            syms.append((addr, size, name))
    syms.sort()
    return [s[0] for s in syms], syms


def symbol_for(addr: int, addrs: list[int],
               syms: list[tuple[int, int, str]]) -> str:
    if not addrs:
        return ""
    i = bisect.bisect_right(addrs, addr) - 1
    if i < 0:
        return ""
    base, size, name = syms[i]
    if size:
        if not (base <= addr < base + size):
            return ""
    elif addr != base:
        return ""
    return f"{name}+0x{addr - base:x}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Decode a Luma3DS ARM11 crash dump.")
    ap.add_argument("dump")
    ap.add_argument("elf", nargs="?", help="matching fnvload.elf / emu.elf")
    ap.add_argument("--stack", action="store_true",
                    help="print every stack word, not only code addresses")
    args = ap.parse_args(argv)

    data = open(args.dump, "rb").read()
    if len(data) < HEADER.size:
        print("error: file is shorter than the dump header", file=sys.stderr)
        return 1
    (magic0, magic1, minor, major, processor, core, etype,
     total, regsz, codesz, stacksz, addsz) = HEADER.unpack_from(data, 0)
    if (magic0, magic1) != MAGIC:
        print(f"error: bad magic {magic0:08x} {magic1:08x}", file=sys.stderr)
        return 1

    print(f"Luma dump v{major}.{minor}, processor {processor}, core {core}, "
          f"exception {etype} ({EXCEPTION_NAMES.get(etype, '?')})")
    print(f"sizes: total {total}, registers {regsz}, code {codesz}, "
          f"stack {stacksz}, extra {addsz}")

    if regsz < 17 * 4:
        print("error: register dump is too short", file=sys.stderr)
        return 1
    regs = struct.unpack_from("<23I", data, HEADER.size)
    addrs, syms = load_symbols(args.elf) if args.elf else ([], [])

    for i, name in enumerate(REG_NAMES):
        value = regs[i]
        extra = f"  {symbol_for(value, addrs, syms)}" if name in ("lr", "pc") else ""
        print(f"{name:4} {value:08x}{extra}")

    cpsr = regs[16]
    thumb = bool(cpsr & 0x20)
    pc = regs[15]
    code_off = HEADER.size + regsz
    code = data[code_off:code_off + codesz]
    if code:
        if thumb:
            code_start = pc + 2 - codesz
            word = "Thumb"
        else:
            code_start = pc + 4 - codesz
            word = "ARM"
        print(f"\ncode around PC ({word}, base 0x{code_start:08x}):")
        for i in range(0, len(code), 4):
            chunk = code[i:i + 4]
            print(f"  {code_start + i:08x}: {chunk.hex(' ')}")

    stack_off = code_off + codesz
    stack = data[stack_off:stack_off + stacksz]
    sp = regs[13]
    print(f"\nstack at 0x{sp:08x} ({len(stack)} bytes):")
    for i in range(0, len(stack) - 3, 4):
        value = struct.unpack_from("<I", stack, i)[0]
        sym = symbol_for(value, addrs, syms) if addrs else ""
        if args.stack or sym:
            print(f"  sp+{i:04x}: {value:08x}  {sym}")

    extra_off = stack_off + stacksz
    extra = data[extra_off:extra_off + addsz]
    if extra:
        name = extra[:8].split(b"\0", 1)[0].decode("ascii", "replace")
        title = struct.unpack_from("<Q", extra, 8)[0] if len(extra) >= 16 else 0
        print(f"\nprocess: {name!r}, title id 0x{title:016x}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
