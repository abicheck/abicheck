"""Observe typeinfo pointers, equality, casts and handlers across ELF load orders."""

import subprocess

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe

HEADER = """
#include <typeinfo>
struct VIS Base { virtual ~Base() = default; };
struct VIS Error : Base {};
extern "C" __attribute__((visibility("default"))) Base* object();
extern "C" const std::type_info* identity();
extern "C" void raise_error();
"""
PROVIDER = """
#include "api.hpp"
extern "C" __attribute__((visibility("default"))) Base* object(){static Error e; return &e;}
extern "C" const std::type_info* identity(){return &typeid(Error);}
extern "C" void raise_error(){throw Error();}
"""
PLUGIN = """
#include "api.hpp"
extern "C" int observe(Base* p,const std::type_info* id,void (*raise)()){
    int caught=0;
    try {raise();} catch(const Error&) {caught=1;} catch(...) {caught=2;}
    return 1000*(id==&typeid(Error)) + 100*(*id==typeid(Error))
        + 10*(dynamic_cast<Error*>(p)!=nullptr) + caught;
}
"""
CLIENT = """
#include <cstdio>
#include <dlfcn.h>
#include "api.hpp"
int main(int argc,char** argv){
    if(argc!=4) return 2;
    void* a=dlopen(argv[1],RTLD_NOW|RTLD_GLOBAL);
    void* b=dlopen(argv[2],RTLD_NOW|RTLD_GLOBAL);
    if(!a||!b) return 3;
    bool plugin_first=argv[3][0]=='1';
    void* lib=plugin_first ? b:a;
    void* plugin=plugin_first ? a:b;
    auto obj=(decltype(&object))dlsym(lib,"object");
    auto id=(decltype(&identity))dlsym(lib,"identity");
    auto raise=(decltype(&raise_error))dlsym(lib,"raise_error");
    auto probe=(int (*)(Base*,const std::type_info*,void(*)()))dlsym(plugin,"observe");
    if(!obj||!id||!raise||!probe) return 4;
    std::printf("%d",probe(obj(),id(),raise));
}
"""


def measure(root, backend):
    rows = []
    for hidden in (False, True):
        path = root / str(int(hidden))
        path.mkdir()
        hdr = path / "api.hpp"
        hdr.write_text(
            HEADER.replace(
                "VIS", '__attribute__((visibility("hidden")))' if hidden else ""
            )
        )

        def compile(source, target, flags):
            subprocess.run(
                ["g++", "-std=c++17", "-x", "c++", "-", *flags, "-o", target],
                cwd=path,
                input=source,
                text=True,
                check=True,
            )

        so = path / "provider.so"
        compile(PROVIDER, so, ["-s", "-shared", "-fPIC"])
        current = snapshot(
            so, [hdr], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        if not hidden:
            baseline = current
            compile(PLUGIN, root / "plugin.so", ["-shared", "-fPIC"])
            compile(CLIENT, root / "client", ["-ldl"])
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        for first in (False, True):
            dsos = [root / "plugin.so", so] if first else [so, root / "plugin.so"]
            actual = subprocess.check_output(
                [root / "client", *dsos, str(int(first))], text=True, timeout=10
            )
            row = dict(
                hidden=hidden,
                plugin_first=first,
                actual=actual,
                expected="111" if hidden else "1111",
                verdict=verdict,
                findings=sorted({(f.kind, f.symbol) for f in findings}),
            )
            rows.append(row)
            if row["actual"] != row["expected"] or verdict != (
                "BREAKING" if hidden else "NO_CHANGE"
            ):
                raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, "g++")
