import AbiLean.MemberPointerBaseAdjustment

open AbiLean.MemberPointerBaseAdjustment

def main : IO Unit := do
  for row in compact do
    let (old, new) := layout row
    IO.println s!"{old.toNat},{new.toNat}"
