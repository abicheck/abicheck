"""Finite client lookup models for enum imports."""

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
RECORD_STATES = ("public", "protected", "private", "absent")
RECORD_CLIENTS = ("external", "derived")
RETARGET_ACCESS = ("public", "protected")
RECORD_CONTROLS = {
    "default-public": "struct Port { using enum status; int stable; };",
    "default-private": "class Port { using enum status; public: int stable; };",
    "individual": "struct Port { using status::ready; using status::busy; int stable; };",
    "ordinary": """struct Port {
        static constexpr auto ready = status::ready;
        static constexpr auto busy = status::busy;
        int stable;
    };""",
}


def record_header(state: str) -> str:
    declaration = RECORD_CONTROLS.get(state)
    if declaration is None:
        imports = "" if state == "absent" else f"{state}: using enum status;"
        declaration = f"class Port {{ {imports} public: int stable; }};"
    return (
        "namespace api { enum class status { ready = 7, busy = 11 }; "
        f"{declaration} }}\n"
        "namespace control { enum class status { ready = 42 }; using enum status; }\n"
        'extern "C" int anchor();\n'
    )


def record_accepts(state: str, client: str) -> bool:
    return state in {"public", "default-public", "individual", "ordinary"} or (
        state == "protected" and client == "derived"
    )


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


def retarget_header(
    target: int, spelling: int, *, mixed: bool = False, access: str | None = None
) -> str:
    first, second = TARGETS
    if mixed:
        imports = f"using {first}::ready; using {second}::busy;"
    else:
        owner = TARGETS[target]
        name = f"::api::{owner}" if spelling else owner
        imports = f"using enum {name};"
    if access is not None:
        imports = f"struct Port {{ int stable; {access}: {imports} }};"
    return (
        f"namespace api {{ enum class {first} : int {{ ready = 7, busy = 11 }}; "
        f"enum class {second} : int {{ ready = 7, busy = 11 }}; {imports} }}\n"
        "namespace control { enum class status { ready = 42 }; using enum status; }\n"
        'extern "C" int anchor();\n'
    )
