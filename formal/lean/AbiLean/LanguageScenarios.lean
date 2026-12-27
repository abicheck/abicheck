import AbiLean.PointerCall
import AbiLean.PackIndexing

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

structure Witness where
  row : String
  key : String

def overloadRows : List Witness :=
  masks.flatMap fun o => masks.flatMap fun n =>
    if o != n && !(masks.contains (o ^^^ n)) then []
    else (List.finRange 4).map fun r =>
      let before := selection o r
      let after := selection n r
      ⟨s!"overload,{o},{n},{r.val},{before},{after}", s!"overload,{before},{after}"⟩

theorem preserves_all_callback_types : ∀ (o n : Fin 4),
    (∀ a : Fin 4, o = a → n = a) ↔ o = n := by decide

def qualifierRows (callback : Bool) : List Witness :=
  [false,true].flatMap fun ret => (List.finRange 4).flatMap fun o =>
    (List.finRange 4).flatMap fun n => (List.finRange 4).map fun a =>
      let accepts := fun p => if callback then p == a else callOK ret p a
      let family := if callback then "callback" else "qual"
      let result := outcome (accepts o) (accepts n)
      ⟨s!"{family},{ret.toNat},{o.val},{n.val},{a.val},{result}",
        s!"{family},{ret.toNat},{result},{o == n}"⟩

/-- Bit 0 qualifies the intermediate pointer; bit 1 qualifies the int. -/
def nestedFits (dest src : Fin 4) : Bool :=
  dest.val / 2 == src.val / 2 && src.val % 2 ≤ dest.val % 2

theorem nested_preserves_clients : ∀ (o n : Fin 4),
    (∀ a : Fin 4, nestedFits o a = true → nestedFits n a = true) ↔
      nestedFits n o = true := by decide

def nestedRows : List Witness :=
  [false,true].flatMap fun ret => (List.finRange 4).flatMap fun o =>
    (List.finRange 4).flatMap fun n => (List.finRange 4).map fun a =>
      let accepts := fun p => if ret then nestedFits a p else nestedFits p a
      let result := outcome (accepts o) (accepts n)
      ⟨s!"nested,{ret.toNat},{o.val},{n.val},{a.val},{result}",
        s!"nested,{ret.toNat},{result},{o == n},{o.val / 2 != n.val / 2},{o.val % 2 != n.val % 2}"⟩

private def exact (row : String) : Witness := ⟨row, row⟩

def witnesses : List Witness :=
  nestedRows ++ qualifierRows false ++ qualifierRows true ++
    unions.map (exact ∘ unionRow) ++ bits.map (exact ∘ bitRow) ++ overloadRows

def rows := witnesses.map Witness.row

private def select : List Witness → List Witness
  | [] => []
  | w :: ws =>
    let rest := select ws
    if w.key ∈ rest.map Witness.key then rest else w :: rest

private theorem select_keys (ws : List Witness) :
    ∀ key, key ∈ (select ws).map Witness.key ↔ key ∈ ws.map Witness.key := by
  induction ws with
  | nil => simp [select]
  | cons w ws ih =>
    intro key
    rw [select]
    split
    · rename_i present
      have original := (ih w.key).mp present
      simp only [List.map_cons, List.mem_cons, ih]
      exact ⟨Or.inr, fun h => h.elim (fun eq => eq ▸ original) id⟩
    · simp [ih]

private theorem select_unique (ws : List Witness) :
    ((select ws).map Witness.key).Nodup := by
  induction ws with
  | nil => simp [select]
  | cons w ws ih =>
    rw [select]
    split
    · exact ih
    · rename_i absent
      exact List.nodup_cons.mpr ⟨absent, ih⟩

private theorem select_subset (ws : List Witness) : select ws ⊆ ws := by
  induction ws with
  | nil => simp [select]
  | cons w ws ih =>
    intro x hx
    rw [select] at hx
    split at hx
    · exact List.mem_cons_of_mem _ (ih hx)
    · exact (List.mem_cons.mp hx).elim
        (fun eq => List.mem_cons.mpr (Or.inl eq))
        (fun h => List.mem_cons_of_mem _ (ih h))

/-- Keep the first row for each key, in the order of the full export. -/
def reduced := (select witnesses.reverse).reverse

def reducedRows := reduced.map Witness.row

theorem reduced_subset : reduced ⊆ witnesses := by
  intro w hw
  exact List.mem_reverse.mp (select_subset _ (List.mem_reverse.mp hw))

theorem reduced_covers (key : String) :
    key ∈ reduced.map Witness.key ↔ key ∈ witnesses.map Witness.key := by
  simp only [reduced, List.map_reverse, List.mem_reverse, select_keys]

/-- Transfer holds for observations constant within each modeled key. -/
theorem reduced_preserves {Observation : Type} (observe : Witness → Observation)
    (agrees : ∀ w ∈ witnesses, ∀ v ∈ witnesses, w.key = v.key → observe w = observe v)
    (w : Witness) (hw : w ∈ witnesses) : observe w ∈ reduced.map observe := by
  have keyMem := (reduced_covers w.key).mpr (List.mem_map.mpr ⟨w, hw, rfl⟩)
  obtain ⟨v, hv, same⟩ := List.mem_map.mp keyMem
  exact List.mem_map.mpr ⟨v, hv, agrees v (reduced_subset hv) w hw same⟩

set_option maxRecDepth 50000 in
set_option maxHeartbeats 5000000 in
theorem witness_counts : witnesses.length = 694 ∧ reduced.length = 87 := by decide

/-- Any schedule covering the same modeled observations needs at least 87 rows. -/
theorem reduced_minimum (schedule : List Witness)
    (covers : ∀ key, key ∈ witnesses.map Witness.key → key ∈ schedule.map Witness.key) :
    87 ≤ schedule.length := by
  have subset : (select witnesses.reverse).map Witness.key ⊆ schedule.map Witness.key := by
    intro key hk
    apply covers
    have original := (select_keys witnesses.reverse key).mp hk
    simpa only [List.map_reverse, List.mem_reverse] using original
  have bound := PackIndexing.required_length _ _ (select_unique witnesses.reverse) subset
  have size : (select witnesses.reverse).length = 87 := by
    simpa only [reduced, List.length_reverse] using witness_counts.2
  simpa only [List.length_map, size] using bound

end AbiLean.LanguageScenarios
