import AbiLean.CAbiEvidenceFloor

open AbiLean.CAbiEvidenceFloor

def main : IO Unit :=
  inventory.forM fun (name, contract) => IO.println s!"{name},{label (minimum contract)}"
