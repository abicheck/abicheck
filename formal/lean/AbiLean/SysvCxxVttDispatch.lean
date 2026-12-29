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

end AbiLean.SysvCxxVttDispatch
