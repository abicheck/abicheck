import AbiLean.SysvCxxEmptyBaseAddresses

open AbiLean.SysvCxxPermutations AbiLean.SysvCxxEmptyBaseAddresses

def main : IO Unit :=
  orders.forM fun p =>
    IO.println (String.intercalate "," (
      (String.join ([p.1, p.2.1, p.2.2].map fun i => toString i.val)) ::
      ((observe selected p).map fun i => toString i.val) ++
      geometry.map toString ++ (offsets p).map toString))
