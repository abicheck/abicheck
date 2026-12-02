"""Basic asm string spellings with an independently counted machine-code result."""

from __future__ import annotations

import json

HEAD = "asm-declaration"
MIN_EDITION = 2020
SUBJECT = "fixture::produce"
SPELLINGS = ("ordinary", "adjacent", "raw")
State = tuple[int, str]
CLIENT = '#include "api.hpp"\nextern "C" void consumer() { fixture::produce(); }\n'


def header(state: State) -> str:
    count, spelling = state
    payload = "\n\t".join(["nop"] * count)
    if spelling == "ordinary":
        literal = json.dumps(payload)
    elif spelling == "adjacent":
        before, last = payload[:-3], payload[-3:]
        literal = f"{json.dumps(before)} {json.dumps(last)}"
    else:
        literal = f'R"asm_text({payload})asm_text"'
    return f"""extern "C" int anchor();
namespace fixture {{
inline void produce() {{ asm({literal}); }}
}}
"""
