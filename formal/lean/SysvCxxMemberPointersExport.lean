import AbiLean.SysvCxxMemberPointers

open AbiLean.SysvCxxMemberPointers

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    IO.println s!"{label old}:{label new},{!broken e},{dataValue old.1},{dataValue new.1},{methodValue old.2},{methodValue new.2}"
