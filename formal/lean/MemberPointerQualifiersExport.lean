import AbiLean.MemberPointerQualifiers

def main : IO Unit := do
  for (a, b) in AbiLean.MemberPointerQualifiers.canonical do
    IO.println s!"{a.1.val},{if a.2.1 then 1 else 0},{b.1.val},{if b.2.1 then 1 else 0}"
