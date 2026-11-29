import AbiLean.PointerCall

namespace AbiLean.LanguageScenarios

/-- Indices encode no qualifiers, const, volatile, const volatile. -/
def includes (dest src : Fin 4) : Bool :=
  (dest.val &&& src.val) == src.val

def callOK (returns : Bool) (api client : Fin 4) : Bool :=
  if returns then includes client api else includes api client

theorem const_projection (p a : Bool) :
    callOK false (if p then 1 else 0) (if a then 1 else 0) =
      PointerCall.accepts p a := by cases p <;> cases a <;> decide

/-- Every previously legal direct client remains legal exactly when the
    parameter widens (or, for a return value, the result narrows). -/
theorem preserves_all_clients : ∀ (ret : Bool) (old new : Fin 4),
    (∀ client : Fin 4, callOK ret old client = true → callOK ret new client = true) ↔
      (if ret then includes old new else includes new old) = true := by decide

def outcome (baseline upgrade : Bool) : String :=
  if !baseline then "inapplicable" else if upgrade then "compatible" else "regressed"

/-- Six char-array extents, four packing caps, a uint64_t union alternative,
    and an envelope with a leading and trailing char, x86-64 SysV. -/
abbrev UnionCase := Fin 6 × Fin 4
abbrev BitsCase := Fin 3 × Bool

def unions : List UnionCase :=
  (List.finRange 6).flatMap fun e => (List.finRange 4).map fun p => (e,p)

def bits : List BitsCase :=
  (List.finRange 3).flatMap fun w => [false,true].map fun b => (w,b)

theorem unions_complete : ∀ (e : Fin 6) (p : Fin 4), (e,p) ∈ unions := by decide
theorem unions_unique : unions.Nodup := by decide
theorem bits_complete : ∀ (w : Fin 3) (b : Bool), (w,b) ∈ bits := by decide
theorem bits_unique : bits.Nodup := by decide

def rounded (n a : Nat) : Nat := ((n+a-1)/a)*a

def unionRow (c : UnionCase) : String :=
  let e := #[7,8,9,15,16,17][c.1.val]!
  let a := 2^c.2.val
  let u := rounded (max 8 e) a
  let tail := a+u
  s!"union,{e},{a},{u},{a},{a},{tail},{rounded (tail+1) a}"

def bitRow (c : BitsCase) : String :=
  let w := #[1,16,31][c.1.val]!
  let pos := if c.2 then 32 else w
  s!"bits,{w},{c.2.toNat},{pos},{if c.2 then 8 else 4}"

/-- Candidate indices are mutable &, const &, mutable &&, const &&.
    Receivers have the same indexing. The lists order viable bindings. -/
def preferred (receiver : Fin 4) : List Nat :=
  match receiver.val with
  | 0 => [0,1]
  | 1 => [1]
  | 2 => [2,3,1]
  | _ => [3,1]

def selection (mask : Nat) (r : Fin 4) : Nat :=
  match (preferred r).find? (fun m => mask.testBit m) with
  | some m => m+1
  | none => 0

def masks := [1,2,4,8,3,5,9,6,10,12]

/-- A mask represents every overload set with one or two of the four members. -/
theorem masks_exact : ∀ m : Fin 16,
    m.val ∈ masks ↔ (List.range 4).countP m.val.testBit ∈ [1, 2] := by decide

theorem masks_unique : masks.Nodup := by decide

def overloadRows : List String :=
  masks.flatMap fun o => masks.flatMap fun n =>
    if o != n && !(masks.contains (o ^^^ n)) then []
    else (List.finRange 4).map fun r =>
      s!"overload,{o},{n},{r.val},{selection o r},{selection n r}"

theorem preserves_all_callback_types : ∀ (o n : Fin 4),
    (∀ a : Fin 4, o = a → n = a) ↔ o = n := by decide

def qualifierRows (callback : Bool) : List String :=
  [false,true].flatMap fun ret => (List.finRange 4).flatMap fun o =>
    (List.finRange 4).flatMap fun n => (List.finRange 4).map fun a =>
      let accepts := fun p => if callback then p == a else callOK ret p a
      let family := if callback then "callback" else "qual"
      s!"{family},{ret.toNat},{o.val},{n.val},{a.val},{outcome (accepts o) (accepts n)}"

/-- Bit 0 qualifies the intermediate pointer; bit 1 qualifies the int. -/
def nestedFits (dest src : Fin 4) : Bool :=
  dest.val / 2 == src.val / 2 && src.val % 2 ≤ dest.val % 2

theorem nested_preserves_clients : ∀ (o n : Fin 4),
    (∀ a : Fin 4, nestedFits o a = true → nestedFits n a = true) ↔
      nestedFits n o = true := by decide

def nestedRows : List String :=
  [false,true].flatMap fun ret => (List.finRange 4).flatMap fun o =>
    (List.finRange 4).flatMap fun n => (List.finRange 4).map fun a =>
      let accepts := fun p => if ret then nestedFits a p else nestedFits p a
      s!"nested,{ret.toNat},{o.val},{n.val},{a.val},{outcome (accepts o) (accepts n)}"

def rows := nestedRows ++ qualifierRows false ++ qualifierRows true ++ unions.map unionRow ++ bits.map bitRow ++ overloadRows
end AbiLean.LanguageScenarios
