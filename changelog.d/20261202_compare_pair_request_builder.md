### Changed

- The single-pair `compare` request is now assembled by `abicheck.workflows.compare.pair_request.build_pair_session_request`, a pure function with no Click types. `abicheck/cli_compare_helpers.py` passes its parsed values to it instead of building the `PairSessionRequest` inline. No CLI flag, output or exit code changes.
