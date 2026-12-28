import AbiLean.SysvCxxVirtualMembership

open AbiLean.SysvCxxVirtualMembership

def main : IO Unit :=
  edits.forM fun e => do
    let (a, b) := widths e
    IO.println s!"{label e},{a},{b},{retainedA e}"
