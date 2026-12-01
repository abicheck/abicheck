namespace AbiLean.OverloadUpgrade

/-- Row = two times the edit index plus the argument index (int, long).
    The old API has f(long). Edits retain it, add f(int), or add f(unsigned long).
    Result codes: 1 selects long, 2 selects int, 0 is ambiguous. -/
def result (edit arg : Nat) : Nat :=
  if arg == 1 || edit == 0 then 1 else if edit == 1 then 2 else 0

def rows (mask : Nat) := (List.range 6).filter mask.testBit

/-- Preserve every reachable (edit, rebuilt-client outcome) and both argument types. -/
def coverage (mask : Nat) := (rows mask).foldl (fun bits r =>
  bits ||| 2^(3*(r/2) + result (r/2) (r%2)) ||| 2^(9 + r%2)) 0

def selected := 61

example : coverage selected = coverage 63 := by decide
example : (rows selected).length = 5 := by decide
example : ∀ m : Fin 64, coverage m.val = coverage 63 → 5 ≤ (rows m.val).length := by decide

end AbiLean.OverloadUpgrade
