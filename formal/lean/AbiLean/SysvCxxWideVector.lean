import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxWideVector

open AbiLean.HiddenContracts

inductive Mode
  | base | avx | avx2
  deriving DecidableEq

abbrev Transition := Mode × Mode

def modes : List Mode := [.base, .avx, .avx2]
def transitions : List Transition := modes.flatMap fun a => modes.map fun b => (a, b)

theorem transitions_complete (p : Transition) : p ∈ transitions := by
  rcases p with ⟨a, b⟩
  cases a <;> cases b <;> decide

theorem transitions_unique : transitions.Nodup := by decide
theorem transition_count : transitions.length = 9 := by decide

def Mode.label : Mode → String
  | .base => "base"
  | .avx => "avx"
  | .avx2 => "avx2"

def caseName (p : Transition) : String := p.1.label ++ "-to-" ++ p.2.label

/-- The bit denotes YMM argument transport, rather than byval stack memory. -/
def registerArgument (m : Mode) : Bool := m != .base

def placement (p : Transition) : Bool × Bool := (registerArgument p.1, registerArgument p.2)

/-- With a trivial wrapper and no function-local target override, these modes
    choose either a hidden result pointer or a direct vector result. -/
def resultInRegister (m : Mode) : Bool := m != .base

def resultPlacement (p : Transition) : Bool × Bool :=
  (resultInRegister p.1, resultInRegister p.2)

def resultBroken (p : Transition) : Bool := (resultPlacement p).1 != (resultPlacement p).2

theorem result_placement_sufficient : Exact resultPlacement resultBroken :=
  ⟨fun (old, new) => old != new, fun _ => rfl⟩

theorem result_without_isa_insufficient :
    ¬ Exact (fun _ : Transition => ()) resultBroken := by
  intro h
  cases h.same_label (.base, .base) (.base, .avx) rfl

/-- The non-trivial result always uses a hidden pointer in this matrix. -/
theorem hidden_result_control_insufficient :
    ¬ Exact (fun _ : Transition => true) resultBroken := by
  intro h
  cases h.same_label (.base, .base) (.base, .avx) rfl

/-- Each preceding scalar double consumes one of the eight SSE argument slots. -/
def pressuredRegister (used : Nat) (mode : Mode) : Bool :=
  decide (used < 8) && registerArgument mode

def pressurePlacement (used : Nat) (p : Transition) : Bool × Bool :=
  (pressuredRegister used p.1, pressuredRegister used p.2)

def pressureBroken (used : Nat) (p : Transition) : Bool :=
  (pressurePlacement used p).1 != (pressurePlacement used p).2

theorem last_slot_agrees_with_empty_bank (p : Transition) :
    pressurePlacement 7 p = placement p := rfl

theorem fully_used_bank_stays_on_stack (p : Transition) :
    pressurePlacement 8 p = (false, false) := rfl

theorem target_width_without_pressure_insufficient :
    ¬ Exact (fun p : Nat × Transition => placement p.2)
      (fun p => pressureBroken p.1 p.2) := by
  intro h
  cases h.same_label (7, (.base, .avx)) (8, (.base, .avx)) rfl

theorem pressure_placement_exact (used : Nat) :
    Exact (pressurePlacement used) (pressureBroken used) :=
  ⟨fun (old, new) => old != new, fun _ => rfl⟩

/-- A mixed two-eightbyte aggregate consumes both banks, or neither. -/
def mixedFits (gp sse : Nat) : Bool := decide (gp < 6) && decide (sse < 8)

def afterMixed (gp sse : Nat) : Nat × Nat :=
  if mixedFits gp sse then (gp + 1, sse + 1) else (gp, sse)

def mixedPlacement (gp : Nat) (p : Transition) : Bool × Bool :=
  pressurePlacement (afterMixed gp 7).2 p

def mixedBroken (gp : Nat) (p : Transition) : Bool :=
  (mixedPlacement gp p).1 != (mixedPlacement gp p).2

theorem both_banks_available_consumes_both : afterMixed 5 7 = (6, 8) := rfl

theorem gp_exhaustion_rolls_back_sse : afterMixed 6 7 = (6, 7) := rfl

theorem sse_exhaustion_rolls_back_gp : afterMixed 5 8 = (5, 8) := rfl

theorem fit_keeps_following_vector_on_stack (p : Transition) :
    mixedPlacement 5 p = (false, false) := rfl

theorem rollback_leaves_last_sse_slot (p : Transition) :
    mixedPlacement 6 p = placement p := rfl

theorem sse_and_isa_without_gp_insufficient :
    ¬ Exact (fun p : Nat × Transition => pressurePlacement 7 p.2)
      (fun p => mixedBroken p.1 p.2) := by
  intro h
  cases h.same_label (5, (.base, .avx)) (6, (.base, .avx)) rfl

theorem mixed_placement_exact (gp : Nat) :
    Exact (mixedPlacement gp) (mixedBroken gp) :=
  ⟨fun (old, new) => old != new, fun _ => rfl⟩

def broken (p : Transition) : Bool := (placement p).1 != (placement p).2

/-- 0 for no diagnostic; otherwise the direction of the reported ABI change. -/
def diagnostic (p : Transition) : Nat :=
  if !broken p then 0 else if (placement p).1 then 2 else 1

/-- Native replay always exercises the indirect argument and result. It
    exercises the direct argument and result when the compiler lowerings agree. -/
def native (p : Transition) : List Nat :=
  if broken p || resultBroken p || pressureBroken 7 p || mixedBroken 6 p then [81, 73, 16, 132]
  else [81, 73, 16, 132, 45, 37, 15, 133]

theorem header_only_insufficient : ¬ Exact (fun _ : Transition => ()) broken := by
  intro h
  cases h.same_label (.base, .base) (.base, .avx) rfl

theorem isa_aware_placement_sufficient : Exact placement broken :=
  ⟨fun (old, new) => old != new, fun _ => rfl⟩

theorem pointer_control_does_not_discriminate :
    ¬ Exact (fun p => (native p).head?) broken := by
  intro h
  cases h.same_label (.base, .base) (.base, .avx) rfl

theorem indirect_native_controls_do_not_discriminate :
    ¬ Exact (fun p => (native p).take 2) resultBroken := by
  intro h
  cases h.same_label (.base, .base) (.base, .avx) rfl

def canonical (m : Mode) : Mode := if registerArgument m then .avx else .base
def representative (p : Transition) : Transition := (canonical p.1, canonical p.2)
def representatives : List Transition :=
  transitions.filter fun p => decide (representative p = p)

theorem representative_count : representatives.length = 4 := by decide

theorem representative_complete (p : Transition) : representative p ∈ representatives := by
  rcases p with ⟨a, b⟩
  cases a <;> cases b <;> decide

def joint (p : Transition) :
    (Bool × Bool) × (Bool × Bool) × (Bool × Bool) × (Bool × Bool) ×
      (Bool × Bool) × (Bool × Bool) × Nat × List Nat :=
  (placement p, resultPlacement p, pressurePlacement 7 p, pressurePlacement 8 p,
    mixedPlacement 5 p, mixedPlacement 6 p, diagnostic p, native p)

theorem joint_representative (p : Transition) : joint (representative p) = joint p := by
  rcases p with ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem representative_exact (p q : Transition) :
    joint p = joint q ↔ representative p = representative q := by
  constructor
  · intro same
    exact congrArg (fun x : Bool × Bool =>
      (if x.1 then Mode.avx else Mode.base, if x.2 then Mode.avx else Mode.base))
      (congrArg Prod.fst same)
  · intro same
    rw [← joint_representative p, ← joint_representative q, same]

theorem minimum_joint (qs : List Transition)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxWideVector
