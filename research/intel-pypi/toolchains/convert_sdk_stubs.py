# SPDX-License-Identifier: Apache-2.0
"""Copy a macOS 10.12 SDK with linker stubs that ld64 253.9 can read."""

from __future__ import annotations

import argparse
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml


class StubLoader(yaml.CSafeLoader):
    pass


class StubDumper(yaml.CSafeDumper):
    def ignore_aliases(self, data: Any) -> bool:
        return True


StubLoader.add_constructor(
    "!tapi-tbd-v2", lambda loader, node: loader.construct_mapping(node, deep=True)
)
StubDumper.add_representer(
    list,
    lambda dumper, items: dumper.represent_sequence(
        "tag:yaml.org,2002:seq",
        items,
        flow_style=all(isinstance(item, str) for item in items),
    ),
)


def convert_stub(text: str) -> str:
    loader = StubLoader(text)
    try:
        stub = loader.get_single_data()
    finally:
        loader.dispose()
    result = {
        key: stub[key]
        for key in (
            "archs",
            "platform",
            "install-name",
            "current-version",
            "compatibility-version",
            "swift-version",
            "objc-constraint",
        )
        if key in stub
    }
    exports = []
    for block in stub.get("exports", []):
        export = {"archs": block["archs"]}
        if "allowable-clients" in block:
            export["allowed-clients"] = block["allowable-clients"]
        for key in (
            "re-exports",
            "symbols",
            "objc-classes",
            "objc-ivars",
            "weak-def-symbols",
            "thread-local-symbols",
        ):
            if key in block:
                export[key] = block[key]
        if len(export) != len(block):
            raise ValueError(f"Unsupported export fields in {stub['install-name']}")
        exports.append(export)
    if exports:
        result["exports"] = exports

    rendered = yaml.dump(
        result,
        Dumper=StubDumper,
        sort_keys=False,
        explicit_start=True,
        explicit_end=True,
    )
    # The old linker's tokenizer needs spaces around flow-list brackets.
    boundaries = [0]
    for token in yaml.scan(rendered, Loader=yaml.CSafeLoader):
        if isinstance(token, yaml.tokens.FlowSequenceStartToken):
            boundaries.append(token.end_mark.index)
        elif isinstance(token, yaml.tokens.FlowSequenceEndToken):
            boundaries.append(token.start_mark.index)
    boundaries.append(len(rendered))
    normalized = " ".join(
        rendered[start:end] for start, end in zip(boundaries, boundaries[1:])
    )
    if yaml.safe_load(normalized) != result:
        raise ValueError(f"Stub serialization changed {stub['install-name']}")
    return normalized


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    source = args.source.resolve()
    destination = args.destination.resolve()
    if destination.is_relative_to(source):
        parser.error("destination must be outside the source SDK")
    shutil.copytree(source, destination, symlinks=True)
    for stub in source.rglob("*.tbd"):
        if not stub.is_symlink():
            converted = convert_stub(stub.read_text(encoding="utf-8"))
            (destination / stub.relative_to(source)).write_text(
                converted, encoding="utf-8"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
