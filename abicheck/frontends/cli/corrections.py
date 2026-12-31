# SPDX-License-Identifier: Apache-2.0
"""Copyable fixes for common two-input compare invocations. Never execute them."""

from __future__ import annotations

import shlex
from pathlib import Path

import click

_SIDED = {
    f"--{side}-{name}": (f"--{name}", f"{side}=")
    for side in ("old", "new")
    for name in ("header", "include", "build-info", "sources", "root", "debug-info")
}
_RENAMED = {"--write": "--output", "--version": "--label", "--abi3": "--abi3-floor"}
_SUFFIXES = {".json": "json", ".md": "markdown", ".sarif": "sarif", ".html": "html"}


def _rewrite(args: tuple[str, ...], ctx: click.Context) -> list[str] | None:
    options = {
        flag: param
        for param in ctx.command.params
        if isinstance(param, click.Option)
        for flag in param.opts
    }
    operands = []
    flags = []
    outputs = []
    legacy_format = None
    rest = iter(args)
    for token in rest:
        if not token.startswith("-"):
            operands.append(token)
            continue
        key, sep, value = token.partition("=")
        if key == "--json" and not sep:
            outputs.append("json=-")
            continue
        if key == "--format" and legacy_format is None:
            legacy_format = value if sep else next(rest, "")
            continue
        name, prefix = _SIDED.get(key, (_RENAMED.get(key, key), ""))
        option = options.get(name)
        # Do not echo arbitrary config values or try to parse compound flags.
        if (
            option is None
            or option.nargs != 1
            or name in {"--set", "--dry-run", "--no-baseline", "--define", "-D"}
        ):
            return None
        if option.is_flag:
            if sep:
                return None
            flags.append(name)
            continue
        if not sep:
            value = next(rest, "")
        if not value or (value.startswith("-") and value != "-"):
            return None
        if option.name == "exports":
            outputs.append(value)
        else:
            flags.extend([name, prefix + value])
    if len(operands) != 2:
        return None
    exports = _fix_exports(ctx, options["--output"], outputs, legacy_format, operands)
    if exports is None:
        return None
    for item in exports:
        flags.extend(["-o", item])
    return operands + flags


def _fix_exports(
    ctx: click.Context,
    option: click.Option,
    outputs: list[str],
    legacy_format: str | None,
    operands: list[str],
) -> list[str] | None:
    if legacy_format is not None:
        if len(outputs) > 1 or any("=" in item for item in outputs):
            return None
        outputs = [f"{legacy_format}={outputs[0] if outputs else '-'}"]
    exports = []
    for item in outputs:
        if "=" not in item:
            fmt = _SUFFIXES.get(Path(item).suffix.lower())
            item = f"{fmt}={item}" if fmt else f"{item}=-"
        exports.append(item)
    if exports:
        # Reuse the real export grammar and collision checks, without invoking
        # the command or loading the inputs.
        request = option.process_value(ctx, tuple(exports))
        for target in request.file_targets:
            if target.destination.resolve() in {
                Path(path).resolve() for path in operands
            }:
                return None
    return exports


def suggested_compare(exc: click.ClickException) -> str | None:
    """Only suggest a retry for a recognized spelling or export grammar error."""
    if isinstance(exc, click.NoSuchOption):
        if exc.option_name not in {*_SIDED, *_RENAMED, "--json", "--format"}:
            return None
    elif not (
        isinstance(exc, click.BadParameter)
        and exc.param is not None
        and exc.param.name == "exports"
    ):
        return None
    ctx = exc.ctx
    if ctx is None or ctx.command.name != "compare":
        return None
    args = ctx.meta.get("abicheck.compare_args", ())
    if any(not arg.isprintable() for arg in args):
        return None
    try:
        fixed = _rewrite(args, ctx)
    except (click.ClickException, OSError, RuntimeError, ValueError):
        return None
    if not fixed or tuple(fixed) == args:
        return None
    return shlex.join(["abicheck", "compare", *fixed])
