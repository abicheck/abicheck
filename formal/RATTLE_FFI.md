# Frozen Rattle consumer pilot

Run `python -m abiforge.run.rattle_ffi OUT` in a fresh directory on Linux
x86-64 with GCC and CastXML. This runs a C control only. Add
`--rattle /absolute/path/to/rattle/rattle` to also build the external
Bazel module and run its client twice. Use a trusted, configured checkout
with Bazel on PATH. The rules and syntax target anthropics/rattle revision
3237c1496. Set RATTLE_ROOT to the same directory for the opt-in pytest.
A requested Rattle build failure propagates, with no C fallback.

Two equal-size integers trade places. The frozen caller sends (1,2).
The provider sends (3,4) back to the frozen callback. The combined result
must be 1234 before and 2143 after replacement. Clients encode these
exact values as process statuses 12 and 21, respectively. Other results
fail the experiment. The loader selects the DSO without recompiling either
consumer. Inspect ffi.json for the clients actually run, the checker verdict
and both moved fields.

The experiment deliberately loads an incompatible definition across a
binary boundary. Observations are specific to the tested machine ABI.
The checker inspects the C interface. The Rattle build disables proofs.
This does not establish a general Rattle ABI or a proof of FFI safety.
