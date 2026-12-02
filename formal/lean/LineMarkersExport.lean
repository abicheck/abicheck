import AbiLean.LineMarkers

open AbiLean.LineMarkers

def main : IO Unit := do
  for row in canonical do
    let ((oldLine, oldFile), (newLine, newFile), _, _) := row
    IO.println s!"{oldLine.toNat},{oldFile.toNat},{newLine.toNat},{newFile.toNat}"
