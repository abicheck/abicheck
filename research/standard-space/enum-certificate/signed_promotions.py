"""Recheck the C++17 enum representation/promotion boundary on Linux x86-64 LP64."""

import argparse
import itertools
import json
import os
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

# name, enum introducer, enum-base, minimum, maximum
CASES = [
    ("positive_" + str(n), "enum", "", 0, n)
    for n in (255, 256, 65535, 65536, 2147483647, 2147483648, 4294967295, 4294967296, 9223372036854775808, 18446744073709551615)
] + [
    ("negative_" + str(-n), "enum", "", n, 17)
    for n in (-128, -129, -32768, -32769, -2147483648, -2147483649)
] + [
    ("fixed_i8", "enum", ": signed char", -128, 127),
    ("fixed_u16", "enum", ": unsigned short", 0, 65535),
    ("fixed_u32", "enum", ": unsigned int", 0, 17),
    ("fixed_i64", "enum", ": long", -17, 17),
    ("scoped_default", "enum class", "", -17, 17),
    ("scoped_u16", "enum class", ": unsigned short", 0, 65535),
]
SOURCE = r"""
#include <cstdarg>
#include <cstdio>
#include <type_traits>
INTRO Code BASE { low = LOW, high = HIGH };
using U = std::underlying_type_t<Code>;
static_assert(sizeof(int)==4 && sizeof(long)==8);
template<class T, class = void> struct Promotion { using type = T; };
template<class T> struct Promotion<T, std::void_t<decltype(+T{})>> { using type = decltype(+T{}); };
using P = Promotion<Code>::type;
static_assert(std::is_same_v<P,Code> || std::is_same_v<P,int> ||
              std::is_same_v<P,unsigned int> || std::is_same_v<P,long> ||
              std::is_same_v<P,unsigned long>);
extern "C" unsigned long long direct(Code x) { return static_cast<unsigned long long>(x); }
extern "C" int profile_id() { return PROFILE_ID; }
extern "C" unsigned long long variable(int n, ...) {
    va_list a; va_start(a,n); P x=va_arg(a,P); int tail=va_arg(a,int); va_end(a);
    return tail==91 ? static_cast<unsigned long long>(x) : -9999999999LL;
}
#ifdef CLIENT
int main() {
    std::printf("%zu %d %d",sizeof(U),std::is_signed_v<U>,
                std::is_same_v<P,Code> ? 0 : std::is_same_v<P,int> ? 1 :
                std::is_same_v<P,unsigned int> ? 2 : std::is_same_v<P,long> ? 3 : 4);
    for (Code x : {Code::low,Code::high}) std::printf(" %llu %llu",direct(x),variable(2,x,91));
    std::printf(" %d", profile_id());
}
#endif
"""


def expected(case, short):
    name, intro, base, lo, hi = case
    fixed = {"": (4, True, 0), ": signed char": (1, True, 1),
             ": unsigned short": (2, False, 1), ": unsigned int": (4, False, 2),
             ": long": (8, True, 3)}
    if base or intro == "enum class":
        size, signed, promotion = fixed[base]
        return size, signed, 0 if intro == "enum class" else promotion
    signed = lo < 0
    size = next(w for w in ((1,2,4,8) if short else (4,8))
                if -(2**(8*w-1)) <= lo and hi < 2**(8*w-int(signed)))
    promotion = 1 if -(2**31)<=lo and hi<2**31 else 2 if lo>=0 and hi<2**32 else 3 if hi < 2**63 else 4
    return size, signed, promotion


def run(job):
    root, index, driver, short, case = job
    name, intro, base, lo, hi = case
    path = root / str(index)
    path.mkdir()
    flags = [driver,"-std=c++17","-O2","-fshort-enums" if short else "-fno-short-enums"]
    header = f"{intro} Code {base} {{ low = {lo}LL, high = {hi}ULL }};"
    declarations = ('extern "C" unsigned long long direct(Code);\n'
                    'extern "C" unsigned long long variable(int,...);\n'
                    'extern "C" int profile_id();\n')
    (path / "api.hpp").write_text(header + "\n" + declarations)
    src = "#include <initializer_list>\n" + SOURCE.replace(
        "INTRO Code BASE { low = LOW, high = HIGH };", '#include "api.hpp"'
    )
    split = src.index('extern "C" unsigned long long direct')
    client = src[:split] + src[src.index("#ifdef CLIENT"):]
    (path/"lib.cc").write_text(src[:src.index("#ifdef CLIENT")])
    (path/"client.cc").write_text(client)
    # The leaf provider uses no runtime functions. Keep startup objects, driver
    # libraries and distro hardening defaults out of the enum ABI comparison.
    provider_flags = ["-nostdlib", "-fno-stack-protector", "-fcf-protection=full"]
    subprocess.run([*flags, *provider_flags, f"-DPROFILE_ID={index}", "-shared",
                    "-fPIC", "-s", "lib.cc", "-Wl,-z,defs", "-o", "libprobe.so"],
                   cwd=path, check=True)
    subprocess.run([*flags,"-DCLIENT","client.cc","-L.","-lprobe","-Wl,-rpath,$ORIGIN","-o","client"],cwd=path,check=True)
    facts=list(map(int,subprocess.check_output([path/"client"],text=True).split()))
    lo %= 2**64
    wanted=[*expected(case,short),lo,lo,hi,hi,index]
    if facts!=wanted:
        raise ValueError((driver,name,short,facts,wanted))
    return dict(index=index,compiler=driver,short=short,case=name,width=facts[0],signed=bool(facts[1]),promotion=facts[2])


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("drivers",nargs="+")
    parser.add_argument("--json",type=Path)
    args=parser.parse_args()
    for driver in args.drivers:
        print(subprocess.check_output([driver,"--version"],text=True).splitlines()[0],
              subprocess.check_output([driver,"-dumpmachine"],text=True).strip())
    with TemporaryDirectory() as tmp:
        jobs=[(Path(tmp),i,*p) for i,p in enumerate(itertools.product(args.drivers,(False,True),CASES))]
        with ThreadPoolExecutor(4) as pool:
            rows=list(pool.map(run,jobs))
        crossings = 0
        for old in rows:
            case = next(c for c in CASES if c[0] == old["case"])
            lo, hi = case[-2:]
            lo %= 2**64
            for new in rows:
                if old["case"] != new["case"]:
                    continue
                libdir = str(Path(tmp)/str(new["index"]))
                exe = Path(tmp)/str(old["index"])/"client"
                out = subprocess.check_output([exe], env={**os.environ, "LD_LIBRARY_PATH":libdir +
                    os.pathsep + os.environ.get("LD_LIBRARY_PATH","")}, text=True)
                if list(map(int,out.split()))[3:] != [lo,lo,hi,hi,new["index"]]:
                    raise ValueError((old,new,out))
                crossings += 1
    print(crossings, "directed substitutions;", 4*crossings, "endpoint calls")
    if args.json:
        args.json.write_text(json.dumps(rows,indent=2)+"\n")
    print(len(rows),"matched profiles;",4*len(rows),"endpoint calls;",Counter(r["promotion"] for r in rows))
