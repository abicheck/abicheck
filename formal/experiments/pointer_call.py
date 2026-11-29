"""Check the C11 direct-call upgrade matrix with a real compiler."""

import argparse
import subprocess
from itertools import product


def compile_call(cc: str, param: bool, arg: bool) -> bool:
    qualifiers = ("", "const ")
    source = (
        f"void api({qualifiers[param]}int *p);\n"
        f"void consumer({qualifiers[arg]}int *p) {{ api(p); }}\n"
    )
    result = subprocess.run(
        [cc, "-std=c11", "-pedantic-errors", "-fsyntax-only", "-x", "c", "-"],
        input=source,
        text=True,
        capture_output=True,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr)
    return result.returncode == 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    calls = {
        (p, a): compile_call(args.cc, p, a) for p, a in product((False, True), repeat=2)
    }
    for old, new, arg in product((False, True), repeat=3):
        baseline, upgrade = calls[old, arg], calls[new, arg]
        if (baseline, upgrade) != (old or not arg, new or not arg):
            raise SystemExit(f"compiler disagrees for {(old, new, arg)}")
        outcome = (
            "inapplicable" if not baseline else "compatible" if upgrade else "regressed"
        )
        print(int(old), int(new), int(arg), outcome)


if __name__ == "__main__":
    main()
