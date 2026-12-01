namespace AbiLean.ClientTypeMatrix

/-- Bits 2, 1 and 0 select the old API, new API and unchanged client type. -/
inductive Rule where
  | exact
  | permitsStrictClient
  deriving DecidableEq

def accepts (rule : Rule) (api client : Bool) : Bool :=
  match rule with
  | .exact => api == client
  | .permitsStrictClient => api || !client

/-- Disjoint bit ranges encode old/new, old/client, new/client, both client
    observations, and the direction of each previously valid client's regression. -/
def obligations (rule : Rule) (row : Nat) : Nat := Id.run do
  let o := row.testBit 2
  let n := row.testBit 1
  let c := row.testBit 0
  let a := accepts rule o c
  let b := accepts rule n c
  let bit := fun (base : Nat) (x y : Bool) => 2^(base + 2*x.toNat + y.toNat)
  return bit 0 o n ||| bit 4 o c ||| bit 8 n c ||| bit 12 a b |||
    (if a && !b then bit 16 o n else 0)

def rows (mask : Nat) := (List.range 8).filter mask.testBit

def coverage (rule : Rule) (mask : Nat) :=
  (rows mask).foldl (fun acc r => acc ||| obligations rule r) 0

def selected (rule : Rule) := if rule == .exact then 109 else 107

theorem sufficient : ∀ a : Rule, coverage a (selected a) = coverage a 255 := by intro a; cases a <;> decide

theorem five_rows : ∀ a : Rule, (rows (selected a)).length = 5 := by intro a; cases a <;> decide

set_option maxRecDepth 4096 in
set_option maxHeartbeats 5000000 in
theorem minimum : ∀ (a : Rule) (m : Fin 256),
    coverage a m.val = coverage a 255 → 5 ≤ (rows m.val).length := by intro a; cases a <;> decide

end AbiLean.ClientTypeMatrix
