"""Replay two frozen C++ member-pointer contracts on x86-64 Linux."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

CXX = os.environ.get("CXX", "g++")
PROVIDER = """
#include "api.hpp"
const void* Right::receiver() { return this; }
static Both complete;
extern "C" int receiver_agrees(Converted method) {
    return (complete.*method)() == static_cast<Right*>(&complete);
}
extern "C" int direct_agrees() {
    Right* base = &complete;
    return base->receiver() == base;
}
Record::Record() = default;
int Record::plain() { return x; }
extern "C" int apply_field(Record* r, Field f) { return f ? r->*f : -1; }
extern "C" int apply_method(Record* r, Method m) { return m ? (r->*m)() : -1; }
int Record::first() { return x; }
int Record::second() { return y; }
extern "C" Record* instance() {
    static Record r;
    r.x = 17;
    r.y = 29;
    return &r;
}
"""
CLIENT = """
#include "api.hpp"
#include <cstdio>
int main() {
    Record* r = instance();
    int Record::* field = &Record::x;
    int (Record::*method)() = &Record::first;
    std::printf("%d %d %d %d %d %d %d %d %d", r->*field, (r->*method)(),
                apply_field(r, field), apply_method(r, method),
                apply_method(r, &Record::plain), apply_field(r, nullptr),
                apply_method(r, nullptr), receiver_agrees(&Right::receiver), direct_agrees());
}
"""


def replay(root, observe=None):
    for label, fields, methods, expected in (
        ("baseline", "x,y", "first second", "17 17"),
        ("control", "x,y", "first second", "17 17"),
        ("fields", "y,x", "first second", "29 17"),
        ("slots", "x,y", "second first", "17 29"),
        ("both", "y,x", "second first", "29 29"),
        ("receiver", "x,y", "first second", "17 17"),
    ):
        expected += " " + expected + " 17 -1 -1" + (" 0 1" if label == "receiver" else " 1 1")
        path = root / label
        path.mkdir()
        virtuals = " ".join(f"virtual int {name}();" for name in methods.split())
        header = f'struct Record {{ Record(); int plain(); int {fields}; {virtuals} }};\nextern "C" Record* instance();'
        header += ("\nusing Field = int Record::*; using Method = int (Record::*)();"
                   '\nextern "C" int apply_field(Record*, Field);'
                   '\nextern "C" int apply_method(Record*, Method);')
        bases = "Right, Left" if label == "receiver" else "Left, Right"
        header += ("\nstruct Left { long tag; };"
                   "\nstruct Right { long tag; const void* receiver(); };"
                   f"\nstruct Both : {bases} {{}};"
                   "\nusing Converted = const void* (Both::*)();"
                   '\nextern "C" int receiver_agrees(Converted);'
                   '\nextern "C" int direct_agrees();')
        (path / "api.hpp").write_text(header)
        (path / "lib.cpp").write_text(PROVIDER)
        subprocess.run([CXX, "-std=c++17", "-O2" if label == "control" else "-O0",
                        "-shared", "-fPIC", "lib.cpp", "-o", "libprobe.so"], cwd=path, check=True)
        if label == "baseline":
            (path / "client.cpp").write_text(CLIENT)
            subprocess.run([CXX, "-std=c++17", "-O0", "client.cpp", "-L.", "-lprobe",
                            "-o", root / "client"], cwd=path, check=True)
        actual = subprocess.check_output([root / "client"], text=True,
                                         env={**os.environ, "LD_LIBRARY_PATH": str(path)})
        if observe is not None:
            observe(label, path, expected, actual)
        print(label, actual)
        if actual != expected:
            raise ValueError(f"{label}: expected {expected}, observed {actual}")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        replay(Path(directory))
