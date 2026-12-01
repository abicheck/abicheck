import AbiLean.ClientTypeMatrix

open AbiLean.ClientTypeMatrix

def main : IO Unit := do
  for array in [true, false] do
    for r in List.range 8 do
      let o := r.testBit 2
      let n := r.testBit 1
      let c := r.testBit 0
      let family := if array then "array" else "noexcept"
      IO.println s!"{family},{o.toNat},{n.toNat},{c.toNat},{(accepts array o c).toNat},{(accepts array n c).toNat},{((selected array).testBit r).toNat}"
