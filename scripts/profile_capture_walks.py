# SPDX-License-Identifier: Apache-2.0
"""Run an abicheck command and print AST/closure traversal counts and peak RSS.

Linux example: python scripts/profile_capture_walks.py dump lib.so -H api.hpp -o sdk.json.zst
Each call counted below processes one node or value in the named walk. Counts
are independent across passes. Peak RSS covers the Python process, in bytes.
"""

from __future__ import annotations

import json
import resource
import sys
import threading
from pathlib import Path

from abicheck.cli import main

WALKS = {
    ("type_graph_walk.py", "_walk_types"),
    ("call_graph.py", "_walk_calls"),
    ("closure_marker_walk.py", "_collect_marking"),
    ("closure_marker_walk.py", "_rewrite_marked_subtrees"),
    ("qualified_name_segments_walk.py", "collect_and_flag"),
    ("qualified_name_segments_walk.py", "_walk_rewrite_strings"),
}


def run() -> None:
    if not sys.platform.startswith("linux"):
        raise SystemExit("Linux is required for peak RSS measurement in KiB")
    visits = {name: 0 for _, name in WALKS}
    lock = threading.Lock()

    def count(frame, event, arg):
        if event == "call":
            code = frame.f_code
            if (
                code.co_name in visits
                and (Path(code.co_filename).name, code.co_name) in WALKS
            ):
                with lock:
                    visits[code.co_name] += 1

    prior_main, prior_worker = sys.getprofile(), threading.getprofile()
    threading.setprofile(count)
    sys.setprofile(count)
    try:
        main(prog_name="abicheck")
    finally:
        sys.setprofile(prior_main)
        threading.setprofile(prior_worker)
        print(
            json.dumps(
                {
                    "node_visits": visits,
                    "python_peak_rss_bytes": resource.getrusage(
                        resource.RUSAGE_SELF
                    ).ru_maxrss
                    * 1024,
                }
            ),
            file=sys.stderr,
        )


if __name__ == "__main__":
    run()
