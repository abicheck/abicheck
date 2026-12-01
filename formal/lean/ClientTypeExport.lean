import AbiLean.ClientTypeMatrix

open AbiLean.ClientTypeMatrix

def main : IO Unit := do
  let families : List (String × Rule) := [
    ("array", .exact), ("noexcept", .permitsStrictClient),
    ("variadic", .permitsStrictClient), ("constructor", .permitsStrictClient)]
  for (family, rule) in families do
    for r in List.range 8 do
      let o := r.testBit 2
      let n := r.testBit 1
      let c := r.testBit 0
      IO.println s!"{family},{o.toNat},{n.toNat},{c.toNat},{(accepts rule o c).toNat},{(accepts rule n c).toNat},{((selected rule).testBit r).toNat}"
