/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ElfWitness

/-! Read actual files using the same pure checker as the kernel proofs.
The CLI and its file I/O are an empirical bridge to the named byte lists. -/
open AbiLean ElfImages ElfProjection

private def fixtures : List (String × List UInt8) :=
  [("old",old),("mixed",mixed),("rebuilt",rebuilt),("control",control),("wide",wide)]

def main (paths : List String) : IO UInt32 := do
  if paths.isEmpty then
    IO.eprintln "usage: lake env lean --run ElfInspect.lean FILE.elf ..."
    return 2
  let mut status : UInt32 := 0
  for path in paths do
    let bytes := (← IO.FS.readBinFile path).data.toList
    match inspect bytes with
    | none =>
      IO.eprintln s!"{path} outside the supported fragment"
      status := 1
    | some r =>
      let name := ((fixtures.find? fun pair => pair.2 == bytes).map Prod.fst).getD "unlisted"
      IO.println s!"{path} {name} target={r.target} RDI={r.ptr} offset={r.off} EAX={r.value} exit={r.value % 256}"
  return status
