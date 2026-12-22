# Differential C++ source pairs

Run `python -m abiforge.run.source_twins OUT --driver g++` or choose
`clang++` on Linux x86-64. Use a fresh directory. Each comparison retains
the CLI report, logs and library inputs. The command exits nonzero on
disagreement. The summary in `twins.json` includes the actual verdict.

The reference client uses a fixed exported C name and an unchanged function
type. The compiler checks that type. The client passes a null record pointer
that the library never dereferences. It observes the offset of the payload
through the return value. This tests offsets and binary decisions only.
An alias can change the source surface and yield a risk warning. The control
adds an integer ahead of the payload and must move the field from bit 32 to
bit 64. Reordering declarations alone must leave the ABI intact.
