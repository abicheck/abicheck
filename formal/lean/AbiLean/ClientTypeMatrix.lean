namespace AbiLean.ClientTypeMatrix

/-- Bits 2, 1 and 0 select the old API, new API and unchanged client type. -/
def accepts (array api client : Bool) : Bool :=
  if array then api == client else api || !client

/-- Disjoint bit ranges encode old/new, old/client, new/client, both client
    observations, and the direction of each previously valid client's regression. -/
def obligations (array : Bool) (row : Nat) : Nat := Id.run do
  let o := row.testBit 2
  let n := row.testBit 1
  let c := row.testBit 0
  let a := accepts array o c
  let b := accepts array n c
  let bit := fun (base : Nat) (x y : Bool) => 2^(base + 2*x.toNat + y.toNat)
  return bit 0 o n ||| bit 4 o c ||| bit 8 n c ||| bit 12 a b |||
    (if a && !b then bit 16 o n else 0)

def rows (mask : Nat) := (List.range 8).filter mask.testBit

def coverage (array : Bool) (mask : Nat) :=
  (rows mask).foldl (fun acc r => acc ||| obligations array r) 0

def selected (array : Bool) := if array then 109 else 107

theorem sufficient : ∀ a : Bool, coverage a (selected a) = coverage a 255 := by decide

theorem five_rows : ∀ a : Bool, (rows (selected a)).length = 5 := by decide

set_option maxRecDepth 4096 in
set_option maxHeartbeats 5000000 in
theorem minimum : ∀ (a : Bool) (m : Fin 256),
    coverage a m.val = coverage a 255 → 5 ≤ (rows m.val).length := by decide

end AbiLean.ClientTypeMatrix
