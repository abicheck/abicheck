import AbiLean.SysvCxxMemberPointers

open AbiLean.SysvCxxMemberPointers

def main : IO Unit :=
  layoutEdits.forM fun e => do
    let (old, new) := e
    let (oldOffset, newOffset) := (rightOffset old, rightOffset new)
    IO.println s!"{layoutLabel old}-to-{layoutLabel new},{layoutBroken e},{dataOffset oldOffset .right},{dataOffset newOffset .right},{oldOffset},{newOffset}"
