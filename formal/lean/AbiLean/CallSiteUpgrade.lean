namespace AbiLean.CallSiteUpgrade

/-- The static type supplies the default; an explicit argument bypasses both defaults.
    Rows are base omitted, derived omitted, base explicit, derived explicit. -/
def argument (row : Nat) (updated : Bool) : Nat :=
  if row ≥ 2 then 9 else if row == 1 then 5 else if updated then 7 else 3

def rows (mask : Nat) := (List.range 4).filter mask.testBit

/-- Cover all argument-value transitions and both static receiver types. -/
def covers (mask : Nat) := (List.range 4).all fun r =>
  (rows mask).any (fun s => argument s false == argument r false &&
                            argument s true == argument r true) &&
  (rows mask).any (fun s => s%2 == r%2)

def virtualSelection : Nat := 7

example : covers virtualSelection = true := by decide
example : (rows virtualSelection).length = 3 := by decide
example : ∀ m : Fin 16, covers m.val = true → 3 ≤ (rows m.val).length := by decide

/-- Constructor tags: 1 is the two-int constructor, 2 the list constructor. -/
def ctor (braces updated : Bool) := if braces && updated then 2 else 1

/-- Cover every reachable constructor choice on rebuild. -/
def ctorCovers (mask : Nat) := [false, true].all fun b =>
  [false, true].any fun s => mask.testBit s.toNat && ctor s true == ctor b true

def ctorSelection : Nat := 3

example : ctorCovers ctorSelection = true := by decide
example : ∀ m : Fin 4, ctorCovers m.val = true →
    ([false, true].filter (fun b => m.val.testBit b.toNat)).length = 2 := by decide

/-- Bit 0 qualifies the function name; bit 1 supplies Base instead of Item.
    Only the unqualified Item call can find the newly declared hidden friend. -/
def adlTarget (r : Nat) (updated : Bool) : Nat :=
  if updated && r == 0 then 2 else 1

/-- Exercise capture plus both independent controls: suppress argument-dependent
    lookup on the same argument, or keep lookup enabled and change the argument. -/
def adlCovers (mask : Nat) : Bool :=
  (rows mask).any (fun r => adlTarget r true != adlTarget r false) &&
  (rows mask).any (fun r => r.testBit 0 && !(r.testBit 1) && adlTarget r true == 1) &&
  (rows mask).any (fun r => !(r.testBit 0) && r.testBit 1 && adlTarget r true == 1)

def adlSelection : Nat := 7

example : adlCovers adlSelection = true := by decide
example : ∀ m : Fin 16, adlCovers m.val = true → 3 ≤ (rows m.val).length := by decide

end AbiLean.CallSiteUpgrade
