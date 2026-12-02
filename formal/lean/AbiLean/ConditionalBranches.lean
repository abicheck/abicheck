namespace AbiLean.ConditionalBranches

/-- Branch 1 wins before the alternate selector is tested. Reversing the
    alternate test exchanges branches 2 and 3 only when the first is absent. -/
def arm (release first alternate : Bool) : Nat :=
  if first then 1 else if alternate != release then 2 else 3

def rows (mask : Nat) := (List.range 4).filter mask.testBit

def coverage (old new : Bool) (mask : Nat) := (rows mask).foldl (fun acc r =>
  let a := r.testBit 1
  let b := r.testBit 0
  acc ||| 2^(4 * arm old a b + arm new a b)) 0

def selected := 7

theorem sufficient (old new : Bool) :
    coverage old new selected = coverage old new 15 := by
  cases old <;> cases new <;> decide

theorem three_scenarios : (rows selected).length = 3 := by decide

theorem minimum (old new : Bool) : ∀ mask : Fin 16,
    coverage old new mask.val = coverage old new 15 → 3 ≤ (rows mask.val).length := by
  cases old <;> cases new <;> decide

end AbiLean.ConditionalBranches
