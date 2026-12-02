namespace AbiLean.CoroutineBodies

def result (release : Bool) (input : Nat) : Nat :=
  input * (1 + release.toNat)

def selected (old new : Bool) : Nat := if old == new then 1 else 3

def rows (mask : Nat) := (List.range 3).filter mask.testBit

/-- For a fixed ordered release pair, retain both possible answers to
    "does this input give the same result?" -/
def coverage (old new : Bool) (mask : Nat) := (rows mask).foldl (fun acc input =>
  acc ||| if result old input == result new input then 1 else 2) 0

theorem sufficient (old new : Bool) :
    coverage old new (selected old new) = coverage old new 7 := by
  cases old <;> cases new <;> decide

theorem pair_minimum (old new : Bool) : ∀ mask : Fin 8,
    coverage old new mask.val = coverage old new 7 →
    (rows (selected old new)).length ≤ (rows mask.val).length := by
  cases old <;> cases new <;> decide

theorem six_scenarios : (rows (selected false false)).length +
    (rows (selected false true)).length + (rows (selected true false)).length +
    (rows (selected true true)).length = 6 := by decide

theorem minimum (a b c d : Fin 8)
    (ha : coverage false false a.val = coverage false false 7)
    (hb : coverage false true b.val = coverage false true 7)
    (hc : coverage true false c.val = coverage true false 7)
    (hd : coverage true true d.val = coverage true true 7) :
    6 ≤ (rows a.val).length + (rows b.val).length + (rows c.val).length + (rows d.val).length := by
  have h0 := pair_minimum false false a ha
  have h1 := pair_minimum false true b hb
  have h2 := pair_minimum true false c hc
  have h3 := pair_minimum true true d hd
  change 1 ≤ (rows a.val).length at h0
  change 2 ≤ (rows b.val).length at h1
  change 2 ≤ (rows c.val).length at h2
  change 1 ≤ (rows d.val).length at h3
  omega

end AbiLean.CoroutineBodies
