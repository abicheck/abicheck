import AbiLean.SizeSuffix

open AbiLean.SizeSuffix

def main : IO Unit := do
  for row in canonical do
    let (oldUnsigned, oldValue) := literal row.1.1
    let (newUnsigned, newValue) := literal row.2.1
    IO.println s!"{if oldUnsigned then 1 else 0},{oldValue},{if newUnsigned then 1 else 0},{newValue}"
