"""Replay both installation orders for two x86-64 Linux ELF DSOs."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path


def replay(cc, root):
    def build(directory, name, source, *flags):
        return subprocess.run(
            [cc, "-x", "c", "-", *flags, "-o", directory / name],
            env={**os.environ, "LC_ALL": "C"},
            input=source,
            capture_output=True,
            text=True,
            check=False,
        )

    def require(result):
        if result.returncode:
            raise RuntimeError(result.stderr)

    for v in (0, 1):
        d = root / str(v)
        d.mkdir()
        require(
            build(
                d,
                "libprovider.so",
                f"int value{v}(void) {{ return 42; }}",
                "-shared",
                "-fPIC",
                "-Wl,-soname,libprovider.so",
            )
        )
        api = (
            "int api(void);\n#define ENTRY api\n"
            if v == 0
            else "int api(void); int new_api(void);\n#define ENTRY new_api\n"
        )
        (d / "api.h").write_text(api)
        impl = f"int value{v}(void); int api(void) {{ return value{v}(); }}"
        if v:
            impl += "int new_api(void) { return api(); }"
        require(
            build(
                d,
                "libshim.so",
                impl,
                "-shared",
                "-fPIC",
                f"-L{d}",
                "-lprovider",
                "-Wl,-soname,libshim.so",
            )
        )

    client = '#include "api.h"\nint main(void) { return ENTRY() == 42 ? 0 : 1; }'

    def link(directory, shim, version):
        return build(
            directory,
            "consumer",
            client,
            f"-I{root / version}",
            f"-L{shim}",
            "-Wl,--allow-shlib-undefined",
            "-lshim",
        )

    require(link(root, root / "0", "0"))
    live = root / "live"
    live.mkdir()
    rebuilt = root / "rebuilt"
    rebuilt.mkdir()
    env = {
        **os.environ,
        "LD_BIND_NOW": "1",
        "LD_LIBRARY_PATH": str(live),
        "LC_ALL": "C",
    }
    observations = []
    for order in ("provider-first", "shim-first"):
        middle = (1, 0) if order == "provider-first" else (0, 1)
        for provider, shim in [(0, 0), middle, (1, 1)]:
            for name, version in (("provider", provider), ("shim", shim)):
                lib = f"lib{name}.so"
                (live / lib).unlink(missing_ok=True)
                (live / lib).symlink_to(root / str(version) / lib)
            for version in (0, 1):
                # A new client is attempted after an installation step.
                if version and (provider, shim) == (0, 0):
                    continue
                binary = root / "consumer"
                outcome = "ran"
                if version:
                    result = link(rebuilt, live, "1")
                    if (
                        result.returncode
                        and (
                            "undefined reference" in result.stderr
                            or "undefined symbol: new_api" in result.stderr
                        )
                        and "new_api" in result.stderr
                    ):
                        outcome = "link-failure"
                    else:
                        require(result)
                    binary = rebuilt / "consumer"
                if outcome == "ran":
                    result = subprocess.run(
                        [binary], env=env, capture_output=True, text=True
                    )
                    if (
                        result.returncode
                        and f"undefined symbol: value{shim}" in result.stderr
                    ):
                        outcome = "load-failure"
                    else:
                        require(result)
                expected = (
                    "link-failure"
                    if version > shim
                    else "load-failure"
                    if provider != shim
                    else "ran"
                )
                if outcome != expected:
                    raise ValueError(
                        (order, provider, shim, version, outcome, expected)
                    )
                observations.append([order, provider, shim, version, outcome])
    return observations


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(replay(args.cc, Path(directory))))
