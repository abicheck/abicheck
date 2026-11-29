"""Controlled SysV AMD64 aggregate calls across the five enum layout classes."""
import argparse
import ctypes
import itertools
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from replay import COMMON, layout

REPS = (2, 3, 7, 0, 4)
PROVIDER = """
extern "C" unsigned long receive(Record r, unsigned tail) {
    unsigned value = 0;
    memcpy(&value, &r.value, sizeof(Code));
    return (static_cast<unsigned long>(tail == 91) << 40) |
           (static_cast<unsigned long>(value) << 8) | static_cast<unsigned char>(r.tag);
}
"""
# invoke(receive, register slot, stack slot, second integer register).
# The first integer register doubles as the trailing argument on a memory call.
BRIDGE = """
.text
.globl invoke
.type invoke,@function
invoke:
    movq %rdi, %rax
    movq %rsi, %rdi
    movq %rcx, %rsi
    pushq %rdx
    call *%rax
    addq $8, %rsp
    ret
.section .note.GNU-stack,"",@progbits
"""


def main(drivers, fill=0):
    if not 0 <= fill <= 255:
        raise ValueError("fill must be a byte")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/"bridge.S").write_text(BRIDGE)
        (root/"provider.cc").write_text(COMMON + PROVIDER)
        subprocess.run(["cc","-shared","-fPIC",root/"bridge.S","-o",root/"bridge.so"],check=True)
        invoke = ctypes.CDLL(str(root/"bridge.so")).invoke
        word = ctypes.c_uint64
        invoke.argtypes = [ctypes.c_void_p, word, word, word]
        invoke.restype = word
        for driver in drivers:
            print(subprocess.check_output([driver,"--version"],text=True).splitlines()[0])
            signatures = defaultdict(list)
            failures = Counter()
            for dst in REPS:
                width, off, _, _ = layout(dst)
                memory = bool(off % width)
                lib = root/f"{drivers.index(driver)}-{dst}.so"
                flags = ["-DLIMIT="+str(255+(dst&1)),
                         "-fshort-enums" if dst&2 else "-fno-short-enums"]
                if dst&4:
                    flags.append("-fpack-struct=1")
                subprocess.run([driver,"-std=c++17","-O2","-shared","-fPIC",*flags,
                                root/"provider.cc","-o",lib],check=True)
                receiver = ctypes.CDLL(str(lib)).receive
                for src in REPS:
                    sw, so, _, _ = layout(src)
                    sm = bool(so % sw)
                    used = 255 | (((1 << (8 * sw)) - 1) << (8 * so))
                    spare = int.from_bytes(bytes([fill]) * 8, "little") & ~used
                    passed = []
                    # Common legal input domain for all five representatives.
                    for v in range(256):
                        raw = spare | 65 | (v << (8*so))
                        reg, stack, second = (91,raw,77) if sm else (raw,99,91)
                        seen = invoke(receiver,reg,stack,second)
                        slot = stack if memory else reg
                        tail = reg & 0xffffffff if memory else second
                        value = (slot >> (8*off)) & ((1 << (8*width))-1)
                        expected = ((tail == 91) << 40) | (value << 8) | (slot & 255)
                        if seen != expected:
                            raise ValueError((src,dst,v,seen,expected))
                        if seen == (1 << 40) | (v << 8) | 65:
                            passed.append(v)
                        else:
                            failures[v] += 1
                    signatures[tuple(passed)].append((src,dst))
            print("passing inputs / ordered class pairs:",
                  [(len(k),len(v)) for k,v in signatures.items()])
            print("failing pairs by marker:", dict(Counter(failures.values())))
            print("zero, one, 17, 255:", [failures[v] for v in (0,1,17,255)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("drivers",nargs="+")
    parser.add_argument("--fill", type=int, default=0)
    args = parser.parse_args()
    main(args.drivers, args.fill)
