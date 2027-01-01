import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxVttDispatch

open AbiLean.HiddenContracts

inductive Variant
  | original | retargeted | relink | symbolic | relr | retargetedSymbolic
  deriving DecidableEq

inductive Kind
  | unchanged | forward | reverse
  deriving DecidableEq

abbrev Edit := Variant × Variant

def edits : List Edit :=
  [(.original, .original), (.original, .retargeted), (.retargeted, .original),
   (.retargeted, .retargeted), (.original, .relink), (.original, .symbolic),
   (.original, .relr), (.retargeted, .retargetedSymbolic),
   (.original, .retargetedSymbolic), (.retargetedSymbolic, .original),
   (.relink, .retargeted), (.retargeted, .relr)]

theorem count : edits.length = 12 := by decide
theorem unique : edits.Nodup := by decide

def Variant.label : Variant → String
  | .original => "old"
  | .retargeted => "vtt-entry"
  | .relink => "relink"
  | .symbolic => "bsymbolic"
  | .relr => "relr"
  | .retargetedSymbolic => "vtt-entry-bsymbolic"

def Kind.label : Kind → String
  | .unchanged => "unchanged"
  | .forward => "forward"
  | .reverse => "reverse"

def name (edit : Edit) : String := edit.1.label ++ "-to-" ++ edit.2.label

def Variant.retargetedEntry : Variant → Bool
  | .retargeted | .retargetedSymbolic => true
  | _ => false

def construction (v : Variant) : Nat := if v.retargetedEntry then 10 else 20

def kind (e : Edit) : Kind :=
  match e.1.retargetedEntry, e.2.retargetedEntry with
  | false, true => .forward
  | true, false => .reverse
  | _, _ => .unchanged

def broken (e : Edit) : Bool := kind e != .unchanged

/-- The retained ELF names identify both targets despite relocation changes.
    The stripped header projection cannot identify the local construction table. -/
def named (e : Edit) : Kind := kind e
def stripped (_ : Edit) : Unit := ()

theorem named_sufficient : Exact named broken :=
  ⟨fun x => x != .unchanged, fun _ => rfl⟩

theorem stripped_insufficient : ¬ Exact stripped broken := by
  intro h
  cases h.same_label (.original, .relink) (.original, .retargeted) rfl

inductive Probe
  | during | completeObject
  deriving DecidableEq

def observation : Probe → Edit → Nat × Nat
  | .during, (old, new) => (construction old, construction new)
  | .completeObject, _ => (30, 30)

def observe (qs : List Probe) (e : Edit) := qs.map fun q => observation q e

def schedule : List Probe := [.during]

theorem native_sufficient : Exact (observe schedule) broken := by
  refine ⟨fun xs => xs.any (fun (a, b) => a != b), ?_⟩
  intro ⟨old, new⟩
  cases old <;> cases new <;> rfl

theorem construction_required (qs : List Probe) (missing : .during ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro h
  have same : observe qs (.original, .relink) = observe qs (.original, .retargeted) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | during => exact False.elim (missing member)
    | completeObject => rfl
  cases h.same_label _ _ same

theorem minimum_probes (qs : List Probe) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => exact False.elim (construction_required [] (by simp) exactness)
  | cons q rest => simp [schedule]

def basis : List Edit :=
  [(.original, .original), (.original, .retargeted), (.retargeted, .original)]

theorem basis_covers (e : Edit) : kind e ∈ basis.map kind := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem basis_distinct : (basis.map kind).Nodup := by decide

theorem minimum_comparisons (selected : List Edit)
    (covers : ∀ e ∈ edits, kind e ∈ selected.map kind) : 3 ≤ selected.length := by
  have subset : basis.map kind ⊆ selected.map kind := by
    intro k member
    obtain ⟨e, he, eq⟩ := List.mem_map.mp member
    have he' : e ∈ edits := by
      simp [basis] at he
      rcases he with rfl | rfl | rfl <;> decide
    exact eq ▸ covers e he'
  simpa [basis] using PackIndexing.required_length _ _ basis_distinct subset

/-- A normalized Itanium table entry after resolving relocations and, for
    a virtual adjustor, reading the displacement for the selected subobject.
    Target identities are stable labels rather than virtual addresses. -/
structure Entry where
  target : Nat
  thisAdjustment : Int
  resultAdjustment : Int
  deriving DecidableEq

structure Tables where
  complete : List Entry
  constructionTables : List (List Entry)

inductive Phase
  | complete
  | construction (table : Nat)
  deriving DecidableEq

def lookup (tables : Tables) (phase : Phase) (slot : Nat) : Option Entry :=
  match phase with
  | .complete => tables.complete[slot]?
  | .construction index => tables.constructionTables[index]?.bind (·[slot]?)

def Entry.invoke (entry : Entry) (receiver : Int) (result : Option Int) :
    Nat × Int × Option Int :=
  (entry.target, receiver + entry.thisAdjustment, result.map (· + entry.resultAdjustment))

inductive Adjustment
  | fixed (delta : Int)
  | tableWord (fixedPart : Int) (index : Nat)

def Adjustment.resolve (words : List Int) : Adjustment → Option Int
  | .fixed delta => some delta
  | .tableWord fixedPart index => words[index]?.map (fixedPart + ·)

structure RawEntry where
  target : Nat
  receiver : Adjustment
  result : Adjustment

def RawEntry.normalized (entry : RawEntry) (receiverWords resultWords : List Int) : Option Entry := do
  let receiver ← entry.receiver.resolve receiverWords
  let result ← entry.result.resolve resultWords
  return ⟨entry.target, receiver, result⟩

def RawEntry.invoke (entry : RawEntry) (receiverWords resultWords : List Int)
    (receiver : Int) (result : Option Int) : Option (Nat × Int × Option Int) := do
  let receiverDelta ← entry.receiver.resolve receiverWords
  let result ← match result with
    | none => some none
    | some value => (entry.result.resolve resultWords).map fun delta => some (value + delta)
  return (entry.target, receiver + receiverDelta, result)

theorem RawEntry.normalization_exact (raw : RawEntry) (receiverWords resultWords : List Int)
    (entry : Entry) (known : raw.normalized receiverWords resultWords = some entry)
    (receiver : Int) (result : Option Int) :
    raw.invoke receiverWords resultWords receiver result = some (entry.invoke receiver result) := by
  cases recv : raw.receiver.resolve receiverWords <;>
    cases ret : raw.result.resolve resultWords <;>
    simp [normalized, RawEntry.invoke, Entry.invoke, recv, ret] at known ⊢
  subst entry
  cases result <;> rfl

theorem RawEntry.null_does_not_read_result_word (raw : RawEntry)
    (receiverWords a b : List Int) (receiver : Int) :
    raw.invoke receiverWords a receiver none = raw.invoke receiverWords b receiver none := rfl

-- The secondary-method vcall fixture retains a target and changes the
-- signed displacement at its selected address-point position.
example :
    let raw : RawEntry := ⟨1, .tableWord 0 0, .fixed 0⟩
    raw.invoke [-16] [] 16 none = some (1, 0, none) ∧
    raw.invoke [8] [] 16 none = some (1, 24, none) := by decide

def dispatch (tables : Tables) (phase : Phase) (slot : Nat)
    (receiver : Int) (result : Option Int) : Option (Nat × Int × Option Int) :=
  (lookup tables phase slot).map (fun entry => entry.invoke receiver result)

/-- Equality of the selected relocation target and both adjustments is
    sufficient for every receiver and nullable result. A non-null result at
    a known coordinate recovers all three fields. -/
theorem dispatch_exact (left right : Tables) (phase : Phase) (slot : Nat) :
    (∀ receiver result, dispatch left phase slot receiver result =
      dispatch right phase slot receiver result) ↔ lookup left phase slot = lookup right phase slot := by
  constructor
  · intro same
    have observed := same 0 (some 0)
    cases l : lookup left phase slot <;> cases r : lookup right phase slot <;>
      simp [dispatch, Entry.invoke, l, r] at observed ⊢
    rcases observed with ⟨target, receiver, result⟩
    rename_i a b
    cases a
    cases b
    simp_all
  · intro same receiver result
    simp [dispatch, same]

def witnessTables (v : Variant) : Tables :=
  ⟨[⟨30, 0, 0⟩], [[⟨construction v, 0, 0⟩]]⟩

theorem witness_construction_dispatch (v : Variant) :
    dispatch (witnessTables v) (.construction 0) 0 0 none = some (construction v, 0, none) := rfl

theorem witness_complete_dispatch (v : Variant) :
    dispatch (witnessTables v) .complete 0 0 none = some (30, 0, none) := rfl

end AbiLean.SysvCxxVttDispatch

namespace AbiLean.SysvCxxVttDispatch

/- V lies at D+16 in the measured diamond. Its L-in-D construction slot
   uses a virtual thunk reading -16. V's own slot has no adjustment.
   After construction, both builds use the same complete-object thunk. -/
def receiverCall (v : Variant) (during : Bool) (base : Int) :=
  let raw : RawEntry := if during && v.retargetedEntry then
    ⟨0, .fixed 0, .fixed 0⟩ else ⟨0, .tableWord 0 0, .fixed 0⟩
  raw.invoke [-16] [] (base + 16) none

theorem receiver_exact (v : Variant) (during : Bool) (base : Int) :
    receiverCall v during base =
      some (0, if during && v.retargetedEntry then base + 16 else base, none) := by
  unfold receiverCall
  split <;> simp [RawEntry.invoke, Adjustment.resolve] <;> omega

theorem receiver_break (e : Edit) (base : Int) :
    (receiverCall e.1 true base ≠ receiverCall e.2 true base ↔ broken e = true) ∧
    receiverCall e.1 false base = receiverCall e.2 false base := by
  simp only [receiver_exact, broken, kind]
  cases e.1.retargetedEntry <;> cases e.2.retargetedEntry <;> simp <;> omega

def targetName (v : Variant) :=
  if v.retargetedEntry then "_ZTV1V+16" else "_ZTC1D0_1L+56"

def targetText (v : Variant) :=
  if v.retargetedEntry then "vtable for V (_ZTV1V) + 16"
  else "construction vtable for L-in-D (_ZTC1D0_1L) + 56"

def entryReport (e : Edit) : Option (String × String × String × String × String) :=
  if targetName e.1 = targetName e.2 then none
  else some ("vtt_entry_target_changed", "_ZTT1D", targetName e.1, targetName e.2,
    "VTT entry changed for 'D': entry 2 (byte offset 16) now points to " ++
    targetText e.2 ++ " instead of " ++ targetText e.1 ++
    ". The VTT size is unchanged. This entry supplies a vtable address point during construction or destruction")

theorem entryReport_exact (e : Edit) :
    ∃ repr ∈ basis, broken e = broken repr ∧ entryReport e = entryReport repr := by
  obtain ⟨repr, mem, eq⟩ := List.mem_map.mp (basis_covers e)
  refine ⟨repr, mem, by rw [broken, broken, eq], ?_⟩
  simp only [kind] at eq
  simp only [entryReport, targetName, targetText]
  cases h : e.1.retargetedEntry <;> cases i : e.2.retargetedEntry <;>
    cases j : repr.1.retargetedEntry <;> cases k : repr.2.retargetedEntry <;>
    simp [h, i, j, k] at eq ⊢

end AbiLean.SysvCxxVttDispatch
