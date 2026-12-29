import AbiLean.SysvCxxExceptions

open AbiLean.SysvCxxBaseCatches

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    IO.println s!"{label old}-to-{label new},{lost e},{narrowed e},{value old},{value new}"
