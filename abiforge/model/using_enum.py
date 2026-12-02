"""Finite client lookup model for namespace-scope enum imports."""

from __future__ import annotations

MIN_EDITION = 2020
DECLARATION = "using-enum-declaration"
DECLARATOR = "using-enum-declarator"
MEMBERS = {"ready": 7, "busy": 11}
IMPORTS = {
    "all": "using enum status;",
    "one": "using status::ready;",
    "none": "",
    "qualified": "using enum ::api::status;",
    "explicit": "using status::ready; using status::busy;",
    "ordinary": "inline constexpr auto ready = status::ready; inline constexpr auto busy = status::busy;",
    "directive": "using namespace alternate;",
}
STATES = ("all", "one", "none")
CONTROLS = ("qualified", "explicit", "ordinary", "directive")
TARGETS = ("first", "second")


def header(state: str) -> str:
    return (
        "namespace api { enum class status { ready = 7, busy = 11 }; }\n"
        "namespace alternate { using enum api::status; }\n"
        f"namespace api {{ {IMPORTS[state]} }}\n"
        "namespace control { enum class status { ready = 42 }; using enum status; }\n"
        'extern "C" int anchor();\n'
    )


def accepts(state: str, member: str) -> bool:
    return state in {"all", *CONTROLS} or (state == "one" and member == "ready")


def retarget_header(target: int, spelling: int, *, mixed: bool = False) -> str:
    first, second = TARGETS
    if mixed:
        imports = f"using {first}::ready; using {second}::busy;"
    else:
        owner = TARGETS[target]
        name = f"::api::{owner}" if spelling else owner
        imports = f"using enum {name};"
    return (
        f"namespace api {{ enum class {first} : int {{ ready = 7, busy = 11 }}; "
        f"enum class {second} : int {{ ready = 7, busy = 11 }}; {imports} }}\n"
        "namespace control { enum class status { ready = 42 }; using enum status; }\n"
        'extern "C" int anchor();\n'
    )
