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

namespace AbiLean.ConstraintOverload

/-- C++ fixture array extents. The returns identify the selected declaration. -/
def extent (argument : Nat) : Nat := if argument == 3 then 8 else argument + 1

/-- 0: no viable overload, 1: ordinary, 2: preferred, 3: ambiguous.
    Release 1 substitutes an independently defined atomic constraint with
    the same truth value. Release 2 raises the preferred overload's floor. -/
def result (release size : Nat) : Nat :=
  if size < 2 then 0
  else if size < (if release == 2 then 5 else 3) then 1
  else if release == 1 then 3 else 2

def rows (mask : Nat) := (List.range 4).filter mask.testBit

/-- Observe the edit, old outcome and new outcome, including the selected
    declaration or the reason that overload resolution rejects the call. -/
def coverage (release mask : Nat) := (rows mask).foldl (fun bits r =>
  let size := extent r
  bits ||| 2^(4*result 0 size + result release size)) 0

def selected (release : Nat) : Nat := if release == 2 then 15 else 7

theorem sufficient : ∀ release : Fin 3,
    coverage release.val (selected release.val) = coverage release.val 15 := by decide

theorem ten_scenarios :
    (rows (selected 0)).length + (rows (selected 1)).length + (rows (selected 2)).length = 10 := by
  decide

theorem edit_minimum : ∀ (release : Fin 3) (m : Fin 16),
    coverage release.val m.val = coverage release.val 15 →
    (rows (selected release.val)).length ≤ (rows m.val).length := by decide

theorem minimum (a b c : Fin 16)
    (ha : coverage 0 a.val = coverage 0 15)
    (hb : coverage 1 b.val = coverage 1 15)
    (hc : coverage 2 c.val = coverage 2 15) :
    10 ≤ (rows a.val).length + (rows b.val).length + (rows c.val).length := by
  have h0 := edit_minimum 0 a ha
  have h1 := edit_minimum 1 b hb
  have h2 := edit_minimum 2 c hc
  change 3 ≤ (rows a.val).length at h0
  change 3 ≤ (rows b.val).length at h1
  change 4 ≤ (rows c.val).length at h2
  omega

end AbiLean.ConstraintOverload
