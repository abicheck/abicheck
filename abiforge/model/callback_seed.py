"""The ``cxx_callback`` seed: a public API that takes ``std::function``.

``<functional>`` brings in about 36,000 preprocessed lines. A dump of a header
that includes it takes about ten times as long as one that does not, so the
edits that need it have this seed to themselves. The broad C++ seeds
(``cxx_more``, ``cxx_src``) keep to headers that are cheap to parse. Gated
(``cb.gate``): only the operators that name the gate edit it.
"""

from __future__ import annotations

GATE = "cb.gate"
_VIS_OPEN = "#pragma GCC visibility push(default)"
_VIS_CLOSE = "#pragma GCC visibility pop"

ROLES: dict[str, tuple[str, str]] = {
    GATE: ("", ""),
    "cb.overload": (
        "int set_callback(std::function<int()>&& callback);",
        "int set_callback(std::function<int()>&& callback) { return callback ? callback() : 0; }",
    ),
    "cb.wrap": (
        "inline std::function<int()> src_wrap(std::function<int()> cb) { return cb; }",
        "",
    ),
}

HEADER: tuple[str, ...] = (
    "#ifndef EDIT_SEED_CALLBACK_HPP",
    "#define EDIT_SEED_CALLBACK_HPP",
    "#include <functional>",
    _VIS_OPEN,
    "@@cb.overload@@",
    "@@cb.wrap@@",
    _VIS_CLOSE,
    "#endif",
)

SOURCE: tuple[str, ...] = ('#include "edit_seed.h"', "@@cb.overload@@")

CLIENTS: dict[str, str] = {
    "call": r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  auto empty = src_wrap({});
  if (empty) {
    try { (void)empty(); }
    catch (const std::bad_function_call&) { std::puts("empty=throws"); }
  } else {
    std::puts("empty=skipped");
  }
  std::printf("nonempty=%d\n", src_wrap([] { return 11; })());
  std::printf("callback=%d\n", set_callback([] { return 7; }));
  return 0;
}
""",
}
