"""C++17 source acceptance controls, paired by a single declaration or expression."""
import argparse
import subprocess

CASES = {
    "fixed_u8_ceiling": ("enum E: unsigned char { value = 255 };", True),
    "fixed_u8_overflow": ("enum E: unsigned char { value = 256 };", False),
    "fixed_i8_floor": ("enum E: signed char { value = -128 };", True),
    "fixed_i8_underflow": ("enum E: signed char { value = -129 };", False),
    "fixed_u8_negative": ("enum E: unsigned char { value = -1 };", False),
    "unfixed_negative": ("enum E { value = -1 };", True),
    "scoped_implicit": ("enum class E { v }; int x=E::v;", False),
    "scoped_explicit": ("enum class E { v }; int x=static_cast<int>(E::v);", True),
    "unscoped_implicit": ("enum E { v }; int x=E::v;", True),
    "opaque_unfixed": ("enum E;", False),
    "opaque_fixed": ("enum E: int;", True),
    "opaque_scoped": ("enum class E;", True),
}

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("drivers",nargs="+")
    args=parser.parse_args()
    for driver in args.drivers:
        for flags in (["-fshort-enums"], ["-fno-short-enums"]):
            for name,(source,valid) in CASES.items():
                result=subprocess.run([driver,"-std=c++17","-pedantic-errors",*flags,
                                       "-fsyntax-only","-xc++","-"],input=source,
                                      capture_output=True,text=True)
                if result.returncode < 0 or (result.returncode == 0) != valid:
                    raise ValueError((driver,flags,name,result.returncode,result.stderr))
    print(len(args.drivers)*2*len(CASES),"source outcomes matched")
