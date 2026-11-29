"""Bounded Linux x86-64 GCC probes. Run with python research/standard-space/audit_interactions.py."""
import itertools
import os
import re
import subprocess
import tempfile
from pathlib import Path


def command(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs)


def frozen(root, name, header, provider, client, cases):
    work = root / name
    work.mkdir()
    (work / "api.hpp").write_text(header)
    (work / "p.cpp").write_text('#include "api.hpp"\n' + provider)
    (work / "c.cpp").write_text('#include "api.hpp"\n#include <cstdio>\n' + client)
    for index, (flags, expected) in enumerate(cases):
        lib = work / str(index)
        lib.mkdir()
        command("g++", "-std=c++17", "-fPIC", "-shared", *flags, work / "p.cpp",
                "-o", lib / "libprobe.so")
        if index == 0:
            command("g++", "-std=c++17", "-O0", "-fPIC", work / "c.cpp", "-L", lib,
                    "-lprobe", "-o", work / "client")
        result = command(work / "client", env={**os.environ, "LD_LIBRARY_PATH": str(lib)}).strip()
        print(name, index, result)
        if result != expected:
            raise ValueError((name, flags, expected, result))


def transport(root):
    # Read just the tag. At -O2 GCC emits a single register or stack load.
    for wide, packed, full in itertools.product((False, True), repeat=3):
        prefix = ", ".join(f"double a{i}" for i in range(8)) + ", " if full else ""
        attr = "__attribute__((packed))" if packed else ""
        member = "double" if wide else "char"
        src = f"struct {attr} P {{char tag; {member} v;}}; int readtag({prefix}struct P p){{return p.tag;}}"
        (root / "arg.c").write_text(src)
        asm = command("gcc", "-O2", "-S", root / "arg.c", "-o", "-")
        operand = re.search(r"movsbl\s+([^,]+),\s*%eax", asm)
        if not operand:
            raise ValueError(asm)
        expected = "8(%rsp)" if wide and (packed or full) else "%dil"
        print("transport", int(wide), int(packed), int(full), operand[1])
        if operand[1] != expected:
            raise ValueError((expected, operand[1]))


def main(root):
    frozen(root, "member", """
struct A {int value;};
struct B {int value; int read() const;};
#ifdef SWAP
struct D : B,A {};
#else
struct D : A,B {};
#endif
using PM = int (D::*)() const;
extern "C" int invoke(PM);
extern "C" int direct();
""", """
int B::read() const {return value;}
static D object;
static void init(){object.A::value=11; object.B::value=23;}
extern "C" int invoke(PM pm){init(); return (object.*pm)();}
extern "C" int direct(){init(); return object.B::read();}
""", 'int main(){PM pm=&B::read; std::printf("%d %d",direct(),invoke(pm));}',
           [([], "23 23"), (["-O2"], "23 23"), (["-DSWAP"], "23 11")])
    frozen(root, "stride", """
struct Row {int tag;
#ifdef WIDE
int pad;
#endif
};
extern "C" Row rows[];
""", """
extern "C" {
#ifdef WIDE
Row rows[]={{11,37},{23,41}};
#elif defined(LONGER)
Row rows[]={{11},{23},{47}};
#else
Row rows[]={{11},{23}};
#endif
}
""", 'int main(){std::printf("%d %d",rows[0].tag,rows[1].tag);}',
           [([], "11 23"), (["-DLONGER"], "11 23"), (["-DWIDE"], "11 37")])
    frozen(root, "secondary-delete", """
struct Base {virtual ~Base(); long payload;};
extern "C" Base* make();
extern "C" int destroyed();
extern "C" int released();
""", """
#include <new>
struct Other {virtual ~Other() = default; long pad;};
Base::~Base() {}
#ifdef PRIMARY
struct D : Base, Other {
#else
struct D : Other, Base {
#endif
    ~D() override;
    static void operator delete(void* address);
};
static void* allocation;
static int count, correct;
D::~D(){++count;}
void D::operator delete(void* address){
    correct = address == allocation;
    ::operator delete(allocation);
}
extern "C" Base* make(){D* p = new D; allocation=p; return p;}
extern "C" int destroyed(){return count;}
extern "C" int released(){return correct;}
""", 'int main(){delete make(); std::printf("%d %d",destroyed(),released());}',
           [([], "1 1"), (["-O2"], "1 1"), (["-DPRIMARY"], "1 1")])
    transport(root)


if __name__ == "__main__":
    print(command("gcc", "-dumpmachine").strip(), command("gcc", "-dumpfullversion").strip())
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp))
