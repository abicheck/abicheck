"""Cross each independently compiled consumer with every provider on x86-64 Linux."""
import argparse
import itertools
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

DIALECTS = ("98", "03", "11", "14", "17", "20", "23")
COMMON = """
#include <stddef.h>
#include <string.h>
enum Code { marker = 17, high = LIMIT };
struct Record { char tag; Code value; };
"""
PRODUCER = """
extern "C" void encode(unsigned char *out) {
    Code v = marker;
    memset(out, 0, 8);
    memcpy(out + offsetof(Record, value), &v, sizeof v);
}
extern "C" void facts(unsigned *out) {
    out[0]=sizeof(Code); out[1]=offsetof(Record,value);
    out[2]=__alignof__(Record); out[3]=sizeof(Record);
}
"""
CONSUMER = """
#include <dlfcn.h>
#include <stdio.h>
int main(int argc, char **argv) {
    for (int i=1;i<argc;++i) {
        void *lib=dlopen(argv[i], RTLD_NOW | RTLD_LOCAL);
        if (!lib) return 2;
        typedef void (*Encode)(unsigned char*);
        typedef void (*Facts)(unsigned*);
        Encode encode=reinterpret_cast<Encode>(dlsym(lib,"encode"));
        Facts facts=reinterpret_cast<Facts>(dlsym(lib,"facts"));
        if (!encode || !facts) return 3;
        unsigned char bytes[8]; unsigned decoded=0, observed[4];
        encode(bytes); facts(observed);
        memcpy(&decoded, bytes+offsetof(Record,value), sizeof(Code));
        printf("%u %u %u %u %u\\n",observed[0],observed[1],observed[2],observed[3],decoded);
        if (dlclose(lib)) return 4;
    }
}
"""


def layout(bits):
    width = (2 if bits & 1 else 1) if bits & 2 else 4
    offset = 1 if bits & 4 else width
    return width, offset, offset, offset + width


def build(job):
    root, index, driver, dialect, bits = job
    flags = [driver, "-std=c++" + dialect, "-DLIMIT=" + str(255 + (bits & 1)),
             "-fshort-enums" if bits & 2 else "-fno-short-enums",
             "-O2" if bits & 8 else "-O0"]
    if bits & 4:
        flags.append("-fpack-struct=1")
    lib, exe = root / f"{index}.so", root / f"{index}.exe"
    subprocess.run([*flags, "-fPIC", "-shared", root/"provider.cc", "-o", lib], check=True)
    subprocess.run([*flags, root/"client.cc", "-ldl", "-o", exe], check=True)
    return bits, lib, exe


def main(drivers):
    for driver in drivers:
        print(subprocess.check_output([driver, "--version"], text=True).splitlines()[0],
              subprocess.check_output([driver, "-dumpmachine"], text=True).strip())
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/"provider.cc").write_text(COMMON + PRODUCER)
        (root/"client.cc").write_text(COMMON + CONSUMER)
        profiles = itertools.product(drivers, DIALECTS, range(16))
        jobs = [(root, i, *profile) for i, profile in enumerate(profiles)]
        with ThreadPoolExecutor(4) as pool:
            builds = list(pool.map(build, jobs))
        counts = Counter()
        for c, _, exe in builds:
            output = subprocess.check_output([exe, *(lib for _, lib, _ in builds)], text=True)
            for line, (p, _, _) in zip(output.splitlines(), builds, strict=True):
                *facts, actual = map(int, line.split())
                width, offset, _, _ = layout(c)
                delta = layout(p)[1] - offset
                wanted = 17 * 256**delta if 0 <= delta < width else 0
                if tuple(facts) != layout(p) or actual != wanted:
                    raise ValueError((exe, p, facts, actual, wanted))
                counts[actual] += 1
        print("profiles", len(builds), "decoded", sorted(counts.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("compilers", nargs="+")
    main(parser.parse_args().compilers)
