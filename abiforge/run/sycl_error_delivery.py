# SPDX-License-Identifier: Apache-2.0
"""Witness synchronous and asynchronous SYCL errors through a public ABI."""

from __future__ import annotations

from abiforge.run.sycl_dpcpp import SyclEdit

_DEFAULT_KIND = "param_default_value_changed"


def _async_fields(default: str) -> dict[str, str]:
    return {
        "api": f"""extern "C" int deliver_async_error(sycl::queue &parent, bool wait_and_deliver,
                                             bool own_handler = {default});""",
        "globals": "#include <atomic>\n#include <exception>",
        "extra": """
int deliver_async_error(queue &parent, bool wait_and_deliver, bool own_handler) {
    std::atomic<int> context_errors{0}, queue_errors{0}, unexpected{0};
    auto handle = [&](std::atomic<int> &count) {
        return [&, sink = &count](exception_list errors) {
            for (const auto &error : errors) {
                try { std::rethrow_exception(error); }
                catch (const sycl::exception &e) {
                    if (e.code() == sycl::make_error_code(errc::runtime) &&
                        &e.category() == &sycl::sycl_category()) {
                        ++*sink;
                    } else {
                        ++unexpected;
                    }
                } catch (...) { ++unexpected; }
            }
        };
    };
    auto device = parent.get_device();
    context ctx(device, handle(context_errors));
    queue q = own_handler ? queue(ctx, device, handle(queue_errors)) : queue(ctx, device);
    q.submit([](handler &h) {
        h.host_task([] { throw sycl::exception(sycl::make_error_code(errc::runtime)); });
    });
    q.wait();
    if (context_errors || queue_errors || unexpected) return -1;
    if (wait_and_deliver) q.wait_and_throw();
    else q.throw_asynchronous();
    if (unexpected || context_errors + queue_errors != 1) return -2;
    q.throw_asynchronous();
    if (unexpected || context_errors + queue_errors != 1) return -3;
    return queue_errors;
}
""",
    }


def _sync_fields(default: str) -> dict[str, str]:
    return {
        "api": f'extern "C" void check_context_list(sycl::queue &parent, bool empty = {default});',
        "globals": "#include <vector>",
        "extra": """
void check_context_list(queue &parent, bool empty) {
    std::vector<device> devices;
    if (!empty) devices.push_back(parent.get_device());
    context check(devices);
}
""",
    }


_SYNC_CHECK = """
    try {
        check_context_list(q);
        if (EXPECT_ERROR) return 2;
    } catch (const sycl::exception &e) {
        if (!EXPECT_ERROR || e.code() != sycl::make_error_code(sycl::errc::invalid) ||
            &e.category() != &sycl::sycl_category()) return 3;
    }
"""


def _default_finding(function: str) -> dict[str, frozenset[tuple[str, str, str, str]]]:
    return {_DEFAULT_KIND: frozenset({(function, "", "false", "true")})}


_ASYNC_CHECK = """
    if (deliver_async_error(q, false) != HANDLER ||
        deliver_async_error(q, true) != HANDLER) return 2;
"""
_ASYNC_CONTEXT_DEFAULT = _async_fields("false")
_FLAGS = ("--offload-new-driver", "-fsycl-targets=spir64")
EDITS = (
    SyclEdit(
        "queue_async_handler_default_changed",
        _ASYNC_CONTEXT_DEFAULT,
        _async_fields("true"),
        "the rebuilt client uses the queue handler, which takes precedence over the context handler",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=_FLAGS,
        consumer="runs",
        headers=True,
        also=frozenset({_DEFAULT_KIND}),
        consumer_check=_ASYNC_CHECK.replace("HANDLER", "0"),
        rebuilt_consumer_check=_ASYNC_CHECK.replace("HANDLER", "1"),
        image_changes=_default_finding("deliver_async_error"),
    ),
    SyclEdit(
        "queue_async_handler_equivalent_default",
        _ASYNC_CONTEXT_DEFAULT,
        _async_fields("(false)"),
        "equivalent defaults pass the pending error to the context handler exactly once",
        frozenset(),
        verdict_min="NO_CHANGE",
        verdict_max="NO_CHANGE",
        flags=_FLAGS,
        consumer="runs",
        headers=True,
        consumer_check=_ASYNC_CHECK.replace("HANDLER", "0"),
        image_changes={_DEFAULT_KIND: frozenset()},
    ),
    SyclEdit(
        "context_empty_device_list_default_changed",
        _sync_fields("false"),
        _sync_fields("true"),
        "the rebuilt client receives a synchronous invalid error from the context constructor",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=_FLAGS,
        consumer="runs",
        headers=True,
        also=frozenset({_DEFAULT_KIND}),
        consumer_check=_SYNC_CHECK.replace("EXPECT_ERROR", "false"),
        rebuilt_consumer_check=_SYNC_CHECK.replace("EXPECT_ERROR", "true"),
        image_changes=_default_finding("check_context_list"),
    ),
)
