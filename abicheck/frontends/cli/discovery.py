# SPDX-License-Identifier: Apache-2.0
"""Read-only topic and JSON views over public Click declarations."""

from __future__ import annotations

import json
import re
import textwrap
from typing import Any

import click

from ...model.tool_version import build_version

# Membership is editorial. Names, values and help come from the active command.
_TOPICS = {
    "headers": "--header --include --define --exclude-header --include-system-declarations",
    "output": "--output --compression --verbose",
    "policy": "--policy --suppress --severity-preset --acknowledgments --pack",
    "evidence": "--depth --sources --build-info --debug-info --provenance",
    "scope": "--contract --used-by --use-cases --since --changed-path --no-baseline --abi3-floor",
    "dependencies": "--follow-deps --search-path --ld-library-path",
    "release": "--variant --select --select-required --bundle-facts-out --bundle-facts-library-manifest --instantiation-manifest",
    "inputs": "--label --dump-manifest --diagnostic-comparison --require-same-generation",
    "config": "--config --set --dry-run --budget --performance-profile",
}

_EXAMPLES = {
    ("compare", "headers"): "old.so new.so --header old=v1/api.h --header new=v2/api.h",
    ("compare", "output"): "old.so new.so -o summary-json=- -o json=report.json",
    ("compare", "policy"): "old.so new.so --severity-preset strict",
    ("compare", "evidence"): "old.so new.so --depth binary",
    ("compare", "scope"): "old.so new.so --contract exports",
    ("dump", "headers"): "lib.so -H include/api.h",
    ("dump", "output"): "lib.so -o baseline.json",
}

COMPARE_BRIEF = {
    "header": "Public header or directory. Repeat for each side or use -H PATH for both. Ignored for snapshots.",
    "include": "Extra include directory for header parsing. Repeat as needed.",
    "defines": "Define a macro for both sides, e.g. -DFEATURE=1.",
    "config": "Use this file instead of the nearest .abicheck.yml.",
    "config_overrides": "Override a config key, e.g. --set 'output.view=[root-cause]'.",
    "policy": "Choose strict_abi, sdk_vendor, plugin_abi or a YAML policy.",
    "suppress": "Apply suppression rules from a YAML file.",
    "severity_preset": "Gate on finding severity. See --help-all for exit codes.",
    "used_by_apps": "Show impact on this client without changing the library gate. Repeat for more clients.",
    "depth": "binary=symbols + metadata + DWARF when present, headers=default. For build or source, supply --sources or --build-info.",
    "sources": "Source checkout or collected evidence pack.",
    "build_info": "Supply build evidence for the selected side.",
    "contract_mode": "Evaluate public declarations, binary exports or all findings. Auto uses config and available evidence.",
    "debug_info": "Load separate debug information for either side.",
    "version": "Assign a version label to a bare library.",
    "dry_run": "Check inputs and settings without comparing. Omit -o.",
}


PAIR_EXITS = {
    0: "No API or ABI break. Check the report for risks.",
    1: "Incomplete required evidence or unconfirmed compatibility",
    2: "API_BREAK (source compatibility)",
    4: "BREAKING (binary compatibility)",
    5: "Time budget exceeded. No verdict.",
    7: "Requested evidence could not be obtained",
    16: "Inputs are not comparable. No verdict.",
    64: "Invalid invocation or input",
}


def pair_exit_help() -> str:
    return "Exit codes for a pair with default policy\n" + "\n".join(
        f" {code:2}  {meaning}" for code, meaning in PAIR_EXITS.items()
    )


def _options(ctx: click.Context) -> dict[str, click.Option]:
    return {
        max(p.opts, key=len): p
        for p in ctx.command.get_params(ctx)
        if isinstance(p, click.Option) and not p.hidden
    }


def _topics(options: dict[str, click.Option], name: str | None) -> dict[str, list[str]]:
    groups = {}
    for topic, names in _TOPICS.items():
        flags = [name for name in names.split() if name in options]
        if flags:
            groups[topic] = flags
    if name == "compare":
        groups["exit-codes"] = []
    return groups


def _brief(option: click.Option, command: str | None) -> str:
    if hasattr(option, "export_formats"):
        return (
            "Repeat -o for multiple reports. Use - for stdout. Formats include "
            + ", ".join(option.export_formats)
            + "."
        )
    if command == "compare" and option.name and option.name in COMPARE_BRIEF:
        return COMPARE_BRIEF[option.name]
    description = " ".join((option.help or "").split())
    # Do not stop mid-example after "e.g." or "etc.".
    first = re.split(
        r"(?<!e\.g\.)(?<!etc\.)(?<=\.) (?=[A-Z])", description, maxsplit=1
    )[0]
    return textwrap.shorten(first, width=150, placeholder="...")


def _topic(ctx: click.Context, param: click.Parameter, value: str | None) -> None:
    if value is None or ctx.resilient_parsing:
        return
    name = ctx.command.name
    options = _options(ctx)
    groups = _topics(options, name)
    topic = value.strip()
    if topic == "list":
        click.echo(f"abicheck {name} --help-topic TOPIC")
        for key, members in groups.items():
            click.echo(f"  {key:<14} {', '.join(members) or 'Default pair exit codes'}")
        click.echo("Use a flag name for its full entry, e.g. --help-topic header")
        ctx.exit()
    if topic == "exit-codes" and name == "compare":
        click.echo(pair_exit_help())
        click.echo("See --help-all for severity settings and audits.")
        ctx.exit()
    flags = groups.get(topic)
    if flags is None:
        flags = [
            key
            for key, opt in options.items()
            if any(
                topic in (flag, flag.lstrip("-"))
                for flag in opt.opts + opt.secondary_opts
            )
        ]
    if not flags:
        raise click.BadParameter(
            f"unknown topic {value!r}. Use 'abicheck {name} --help-topic list' "
            f"or choose {', '.join(groups)}.",
            ctx=ctx,
            param=param,
        )
    click.echo(f"abicheck {name} / {topic}")
    example = _EXAMPLES.get((name or "", topic))
    if example:
        click.echo(f"  abicheck {name} {example}")
    for flag in flags:
        record = options[flag].get_help_record(ctx)
        if record:
            label, description = record
            if topic in groups:
                description = _brief(options[flag], name)
            click.echo(f"\n{label}")
            click.echo(
                textwrap.fill(
                    " ".join(description.split()),
                    width=80,
                    initial_indent="  ",
                    subsequent_indent="  ",
                    break_on_hyphens=False,
                    break_long_words=False,
                )
            )
    if topic in groups:
        click.echo(f"\nFull entry: abicheck {name} --help-topic={flags[0]}")
    ctx.exit()


def _parameter(p: click.Parameter, ctx: click.Context) -> dict[str, Any]:
    data: dict[str, Any] = {"required": p.required, "type": p.type.name}
    # Only literal defaults are part of discovery. Never call a default
    # factory, resolve project settings or serialize Click's UNSET sentinel.
    if type(p.default) in (str, int, float, bool):
        data["default"] = p.default
    if isinstance(p, click.Option):
        data.update(
            flags=p.opts,
            is_flag=p.is_flag,
            multiple=p.multiple,
            summary=_brief(p, ctx.command.name),
        )
        if p.secondary_opts:
            data["secondary_flags"] = p.secondary_opts
        if p.is_flag:
            return data
        if hasattr(p, "export_formats"):
            data["formats"] = p.export_formats
    else:
        data["name"] = p.name
    data.update(nargs=p.nargs, metavar=p.make_metavar(ctx))
    if isinstance(p.type, click.Choice):
        data["choices"] = list(p.type.choices)
    elif p.type.name == "depth":
        from ...model.evidence_depth_levels import USER_DEPTHS

        data["choices"] = [d.value for d in USER_DEPTHS]
    return data


def _describe(ctx: click.Context) -> dict[str, Any]:
    command = ctx.command
    options = _options(ctx)
    node: dict[str, Any] = {
        "summary": command.get_short_help_str(limit=160),
        "arguments": [
            _parameter(p, ctx) for p in command.params if isinstance(p, click.Argument)
        ],
        "options": {key: _parameter(opt, ctx) for key, opt in options.items()},
    }
    if "--help-topic" in options:
        node["topics"] = _topics(options, command.name)
        if command.name == "compare":
            node["default_pair_exit_codes"] = PAIR_EXITS
    if isinstance(command, click.Group):
        children = {}
        for name in command.list_commands(ctx):
            child = command.get_command(ctx, name)
            if child is not None and not child.hidden:
                children[name] = _describe(
                    click.Context(child, info_name=name, parent=ctx)
                )
        node["commands"] = children
    return node


def _json(ctx: click.Context, _param: click.Parameter, value: bool) -> None:
    if value and not ctx.resilient_parsing:
        document = {
            "schema_version": "abicheck.cli.v1",
            "version": build_version(),
            "command": "abicheck" if ctx.parent is None else ctx.command.name,
            **_describe(ctx),
        }
        click.echo(json.dumps(document, sort_keys=True, separators=(",", ":")))
        ctx.exit()


json_help = click.option(
    "--help-json",
    is_flag=True,
    is_eager=True,
    expose_value=False,
    callback=_json,
    help="Describe this command and its subcommands as JSON and exit.",
)
topic_help = click.option(
    "--help-topic",
    metavar="TOPIC",
    is_eager=True,
    expose_value=False,
    callback=_topic,
    help="Show a topic or flag. Use 'list' for topics.",
)
