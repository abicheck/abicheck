"""Measure enum call transport independently from record representation."""
import argparse
import itertools
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from replay import COMMON, DIALECTS, layout

# Assume the x86-64 System V calling convention. Locate the independent
# trailing argument to distinguish register from memory aggregate transport.
CAPTURE = """
.text
.globl capture
.type capture,@function
capture:
    cmpl $123456789, %edi
    jne .Lreg
    movl $1, %edx
    movq 8(%rsp), %rax
    ret
.Lreg:
    cmpl $123456789, %esi
    jne .Lbad
    xorl %edx, %edx
    movq %rdi, %rax
    ret
.Lbad:
    ud2
.section .note.GNU-stack,"",@progbits
"""
PROVIDER = """
#include <stdarg.h>
extern "C" unsigned direct(Code c, int tail) { return tail == 91 ? c : 999; }
extern "C" unsigned aggregate(Record r, int tail) {
    return tail == 91 && r.tag == 65 ? r.value : 999;
}
extern "C" unsigned variable(int count, ...) {
    va_list ap;
    va_start(ap,count);
    int value = va_arg(ap,int);
    int tail = va_arg(ap,int);
    va_end(ap);
    return tail == 91 ? value : 999;
}
"""
CLIENT = """
#include <stdio.h>
#include <dlfcn.h>
#include <stdlib.h>
struct Capture { unsigned long raw, memory; };
extern "C" Capture capture(Record, int);
int main(int argc,char** argv) {
    Record r = {};
    r.tag=65; r.value=marker;
    Capture result=capture(r,123456789);
    unsigned long raw=result.raw;
    if (result.memory != (offsetof(Record,value) % __alignof__(Code) != 0)) return 5;
    unsigned char tag=0; Code code=marker;
    memcpy(&tag,&raw,1);
    memcpy(&code,(char*)&raw+offsetof(Record,value),sizeof code);
    if (tag!=65 || code!=marker) return 1;
    for(int i=1;i<argc;i+=2) {
        void* lib=dlopen(argv[i],RTLD_NOW|RTLD_LOCAL);
        if(!lib) return 2;
        typedef unsigned (*D)(Code,int);
        typedef unsigned (*A)(Record,int);
        typedef unsigned (*V)(int,...);
        D d=reinterpret_cast<D>(dlsym(lib,"direct"));
        A a=reinterpret_cast<A>(dlsym(lib,"aggregate"));
        V v=reinterpret_cast<V>(dlsym(lib,"variable"));
        if(!d || !a || !v) return 3;
        unsigned observed=atoi(argv[i+1]) ? a(r,91) : 0;
        printf("%u %u %u\\n",d(marker,91),v(2,marker,91),observed);
        if(dlclose(lib)) return 4;
    }
}
"""


def build(job):
    root, index, driver, dialect, bits = job
    flags = [driver, "-std=c++"+dialect, "-DLIMIT="+str(255+(bits&1)),
             "-fshort-enums" if bits&2 else "-fno-short-enums",
             "-O2" if bits&8 else "-O0"]
    if bits&4:
        flags.append("-fpack-struct=1")
    library, client = root/f"{index}.so", root/f"{index}.exe"
    subprocess.run([*flags,"-shared","-fPIC",root/"provider.cc","-o",library],check=True)
    subprocess.run([*flags,root/"client.cc",root/"capture.S","-ldl","-o",client],check=True)
    return bits, library, client


def main(drivers):
    for driver in drivers:
        print(subprocess.check_output([driver,"--version"],text=True).splitlines()[0])
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        (root/"capture.S").write_text(CAPTURE)
        for name, body in (("provider",PROVIDER),("client",CLIENT)):
            (root/(name+".cc")).write_text(COMMON+body)
        profiles=itertools.product(drivers,DIALECTS,range(16))
        with ThreadPoolExecutor(4) as pool:
            builds=list(pool.map(build,[(root,i,*p) for i,p in enumerate(profiles)]))
        counts=Counter()
        for bits,_,client in builds:
            args=[client]
            for other,lib,_ in builds:
                args.extend([lib,str(int(layout(bits)==layout(other)))])
            rows=subprocess.check_output(args,text=True).splitlines()
            for row,(other,_,_) in zip(rows,builds,strict=True):
                same=layout(bits)==layout(other)
                expected="17 17 17" if same else "17 17 0"
                if row!=expected:
                    raise ValueError((client,other,row,expected))
                counts[same]+=1
        print("equal layout / crossed layout:",counts[True],counts[False])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("drivers",nargs="+")
    main(parser.parse_args().drivers)
