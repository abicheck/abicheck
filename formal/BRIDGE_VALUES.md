# Differential bridge value tests

This experiment follows the [discussion on Rattle issue 1480](https://github.com/anthropics/rattle/issues/1480#issuecomment-7902346247).
It targets the [text helpers](https://github.com/Zdgsd/rattle-bridge/blob/v0.2.0/src/text.rt)
and the [value mappings](https://github.com/Zdgsd/rattle-bridge/blob/v0.2.0/STRATEGY.md)
of the independent rattle-bridge project.

On Linux with GCC or Clang and Node.js 18+ run

```sh
python -m abiforge.run.bridge_values control --cc gcc
```

Use a fresh output directory. The generator includes every one-byte input,
embedded NUL, malformed UTF-8, BOM, combining marks and supplementary characters.
The C executable reads length-prefixed bytes and returns slice bounds. Python
checks those bounds against explicit byte trimming. Node independently trims
the bytes, strictly decodes UTF-8 and emits UTF-16LE for the trimmed string.
Rattle trims exactly 09, 0a, 0c, 0d and 20 in hex. JavaScript String.trim()
also removes vertical tab and non-breaking spaces.

## Compare a bridge implementation

Feed control/inputs.json to an external adapter. Each array entry supplies
an integer id and a hex byte string named hex. Save one JSON array with
one object per input in any order. Each object has exactly these keys.

- id copies the input identifier.
- trim contains lowercase hex of the trimmed byte slice.
- utf16 contains lowercase UTF-16LE hex of the trimmed string, without an
  added BOM or normalization. Preserve a leading U+FEFF. Use null for
  invalid UTF-8. Never pass invalid bytes as an unchecked Rattle string.
- sha256 is an array of 32 byte integers for the original untrimmed input.

```sh
python -m abiforge.run.bridge_values trial --candidate results.json
```

Inspect summary.json for mismatches by lane, input id, field and reason.
The command fails for any mismatch or invalid inventory. The generated
source files, inputs and observations remain in the output directory.
A control run exercises C, Python and Node. It cannot attest that a supplied
file came from Rattle or that the bridge executed. The digest comparison
checks interoperability with standard libraries, which may share OpenSSL.
These finite observations cannot prove foreign contracts or affect ABI gates.

## Run the external Rattle text helpers

On x86-64 Linux, use a trusted, bootstrapped Rattle checkout with Bazel on
PATH, GCC and Node.js 18+. Supply a fresh output directory.

```sh
git clone --branch v0.2.0 --depth 1 https://github.com/Zdgsd/rattle-bridge.git
python -m abiforge.run.bridge_text text-run \
  --rattle-root "$RATTLE_ROOT" --bridge-root ./rattle-bridge
```

The adapter checks the contents of lib.rt and text.rt against commit
`e9629d0a22acc7f7139daa103c359c86109fdeab` and stages just those sources.
It uses the supplied Rattle checkout's rules and optional user.bazelrc.
The generated client calls `trim` on all 273 byte slices. Rattle validates
UTF-8 before calling `trim_str` on the 140 valid inputs. Each observation
in observed.txt has an input id, operation and decimal byte array.
The comparator checks those bytes against the C slice and the UTF-8 encoding
of the Python text reference. Missing, duplicate or unexpected observations
fail the run, including a string observation for malformed UTF-8.

Check text-run/summary.json for both control and bridge errors. The command
exits nonzero on either. Build and client failures retain build.log, any client.log
and partial observations. The Node process runs separately as a control.
Only the two pure Rattle helpers run in the client. This exercises neither
a JS transport nor a bridge digest operation. Bazel builds with proofs
disabled. To run the integration test, set RATTLE_ROOT and RATTLE_BRIDGE_ROOT
to the two checkouts and run `pytest tests/test_bridge_text.py`.
