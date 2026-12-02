"""Three public coroutine bodies whose result changes without a signature edit."""

from .single_factor_edits import HeaderEdit

PUBLIC_FUNCTION = "fixture::produce"

_SUPPORT = """#pragma once
#include <coroutine>
namespace fixture {
struct Task {
  struct promise_type;
  using Handle = std::coroutine_handle<promise_type>;
  struct promise_type {
    int value = 0;
    Task get_return_object() noexcept { return Task{Handle::from_promise(*this)}; }
    std::suspend_never initial_suspend() noexcept { return {}; }
    std::suspend_always final_suspend() noexcept { return {}; }
    void return_value(int v) noexcept { if (v >= 0) value = v; }
    std::suspend_never yield_value(int v) noexcept { value = v; return {}; }
    void unhandled_exception() noexcept { __builtin_trap(); }
  };
  explicit Task(Handle h) noexcept : handle(h) {}
  Task(const Task&) = delete;
  ~Task() { handle.destroy(); }
  int result() const { return handle.promise().value; }
private:
  Handle handle;
};
struct Ready {
  int value;
  bool await_ready() const noexcept { return true; }
  void await_suspend(std::coroutine_handle<>) const noexcept {}
  int await_resume() const noexcept { return value; }
};
}
"""

_BODIES = {
    "await-expression": "co_return co_await Ready{{{local} * {scale}}};",
    "coroutine-return-statement": "co_return {local} * {scale};",
    # A negative final value leaves the value recorded by the yield intact.
    "yield-expression": "co_yield {local} * {scale}; co_return -1;",
}

CLIENT = "int use(int value) { return fixture::produce(value).result(); }"


def header(rule: str, scale: int, *, rename: bool = False) -> str:
    local = "saved" if rename else "input"
    body = _BODIES[rule].format(local=local, scale=scale)
    return (
        '#pragma once\n#include "coroutine_fixture.hpp"\nnamespace fixture {\n'
        f"inline Task produce(int value) {{\n  int {local} = value;\n"
        f"  {body}\n}}\n}}\n"
    )


COROUTINE_HEADERS = tuple(
    HeaderEdit(
        f"{rule}-body",
        rule,
        header(rule, 1),
        header(rule, 2),
        CLIENT,
        compatible=True,
        since=2020,
        include_files=(("coroutine_fixture.hpp", _SUPPORT),),
    )
    for rule in _BODIES
)
