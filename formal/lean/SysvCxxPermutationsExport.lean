import AbiLean.SysvCxxPermutations

open AbiLean.SysvCxxPermutations

def digits (positions : List Position) : String :=
  String.join (positions.map fun p => toString p.val)

def main : IO Unit :=
  orders.forM fun p =>
    IO.println s!"{digits (observe (List.finRange 3) p)},{digits (observe selected p)}"
