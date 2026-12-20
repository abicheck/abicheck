import AbiLean.MixedTransport

open AbiLean.MixedTransport

def bits (r : Route) : String :=
  s!"{r.pairRegs.toNat},{r.intReg.toNat},{r.fpReg.toNat}"

def main : IO Unit := do
  IO.println "gp,fp,rep_gp,rep_fp,old_pair,old_gp,old_fp,new_pair,new_gp,new_fp"
  for p in full do
    let q := representative p
    let (a, b) := key p
    IO.println s!"{p.1},{p.2},{q.1},{q.2},{bits a},{bits b}"
