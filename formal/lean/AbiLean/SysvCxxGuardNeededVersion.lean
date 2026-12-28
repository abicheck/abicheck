import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardNeededVersion

open AbiLean.HiddenContracts

inductive Shape
  | retained | hole | removed
  deriving DecidableEq

inductive Rescue
  | none | beforeLoad | afterLoad
  deriving DecidableEq

def shapes : List Shape := [.retained, .hole, .removed]
def rescues : List Rescue := [.none, .beforeLoad, .afterLoad]

/-- Named provider shape, lazy binding, and rescue arrival. -/
abbrev Profile := Shape × Bool × Rescue

def profiles : List Profile :=
  shapes.flatMap fun shape => [false, true].flatMap fun lazy =>
    rescues.map fun rescue => (shape, lazy, rescue)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨s, l, r⟩
  cases s <;> cases l <;> cases r <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def Shape.label : Shape → String
  | .retained => "retained"
  | .hole => "hole"
  | .removed => "removed"

def Rescue.label : Rescue → String
  | .none => "none"
  | .beforeLoad => "before"
  | .afterLoad => "after"

def caseName (p : Profile) : String :=
  p.1.label ++ (if p.2.1 then "-lazy-" else "-now-") ++ p.2.2.label

def removedNode (p : Profile) : Bool := p.1 == .removed

def movedSymbol (p : Profile) : Bool := p.1 != .retained

def bindings (p : Profile) : Bool × Bool := (movedSymbol p, removedNode p)

def rescueAvailable (p : Profile) : Bool :=
  p.2.2 == .beforeLoad || (p.2.1 && p.2.2 == .afterLoad)

/-- Version needs of the named dependency are checked ahead of the binding mode. -/
def opens (p : Profile) : Bool :=
  !removedNode p && (!movedSymbol p || p.2.1 || p.2.2 == .beforeLoad)

def callSucceeds (p : Profile) : Bool := opens p && (!movedSymbol p || rescueAvailable p)

def runtime (p : Profile) : List Int :=
  if removedNode p then [0, 1, -1, -1, -1]
  else if !opens p then [0, 2, -1, -1, -1]
  else if !callSucceeds p then [1, 3, -1, -1, 0]
  else
    let owner : Int := if rescueAvailable p then 2 else 1
    [1, 0, if rescueAvailable p then 41 else 17, owner, if p.2.1 then 0 else owner]

def released (p : Profile) : Profile := (.retained, p.2)

def broken (p : Profile) : Bool := runtime p != runtime (released p)

theorem removed_named_node_rejects (lazy : Bool) (r : Rescue) :
    runtime (.removed, lazy, r) = [0, 1, -1, -1, -1] := by
  cases lazy <;> cases r <;> rfl

theorem version_node_finding_exact :
    Exact removedNode (fun p => (runtime p)[1]? == some 1) := by
  refine ⟨id, ?_⟩
  intro ⟨s, l, r⟩
  cases s <;> cases l <;> cases r <;> rfl

theorem later_rescue_requires_lazy :
    callSucceeds (.hole, true, .afterLoad) = true ∧
    callSucceeds (.hole, false, .afterLoad) = false := by decide

theorem binary_findings_alone_insufficient : ¬ Exact bindings broken := by
  intro h
  cases h.same_label (.hole, true, .none) (.hole, true, .afterLoad) rfl

theorem load_success_insufficient : ¬ Exact opens broken := by
  intro h
  cases h.same_label (.hole, true, .none) (.retained, true, .none) rfl

theorem findings_binding_mode_and_rescue_suffice :
    Exact (fun p => (bindings p, p.2.1, p.2.2)) broken := by
  refine ⟨fun ((moved, removed), lazy, rescue) =>
    removed || (moved && !(rescue == .beforeLoad || (lazy && rescue == .afterLoad))), ?_⟩
  intro ⟨s, l, r⟩
  cases s <;> cases l <;> cases r <;> rfl

theorem completed_call_suffices : Exact callSucceeds broken := by
  refine ⟨not, ?_⟩
  intro ⟨s, l, r⟩
  cases s <;> cases l <;> cases r <;> rfl

theorem no_observation_insufficient : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (.hole, true, .none) (.retained, true, .none) rfl

def joint (p : Profile) : (Bool × Bool) × List Int := (bindings p, runtime p)

def representative (p : Profile) : Profile :=
  if removedNode p then (.removed, false, .none)
  else if p.2.2 == .afterLoad then (p.1, p.2.1, if p.2.1 then .beforeLoad else .none)
  else p

def representatives : List Profile :=
  profiles.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 9 := by decide

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨s, l, r⟩
  cases s <;> cases l <;> cases r <;> decide

theorem representative_preserves_compatibility (p : Profile) :
    broken (representative p) = broken p := by
  rcases p with ⟨s, l, r⟩
  cases s <;> cases l <;> cases r <;> rfl

theorem representative_exact (p q : Profile) :
    joint p = joint q ↔ representative p = representative q := by
  rcases p with ⟨s, l, r⟩
  rcases q with ⟨a, b, c⟩
  cases s <;> cases l <;> cases r <;> cases a <;> cases b <;> cases c <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardNeededVersion
