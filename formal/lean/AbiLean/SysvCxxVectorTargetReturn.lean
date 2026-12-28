import AbiLean.SysvCxxWideVector

namespace AbiLean.SysvCxxVectorTargetReturn

open AbiLean.HiddenContracts
open AbiLean.SysvCxxWideVector (Mode modes)

inductive Target
  | noAvx | avx
  deriving DecidableEq

inductive Carrier
  | sret | xmmPair | ymm
  deriving DecidableEq

inductive ArgCarrier
  | stack | xmmPair (first : Nat) | ymm (index : Nat) | partialStack | stackPlus32 | splitStack
  deriving DecidableEq

def ArgCarrier.label : ArgCarrier → String
  | .stack => "stack"
  | .xmmPair i => s!"xmm{i}+xmm{i + 1}"
  | .ymm i => s!"ymm{i}"
  | .partialStack => "xmm7+stack"
  | .stackPlus32 => "stack+32"
  | .splitStack => "split-stack"

inductive Prefix
  | none | six | seven | eight | mixedFive | mixedSix | mixedSret | pairZero | pairSix | pairSeven | pairEight
  deriving DecidableEq

/-- The mixed record uses an SSE slot if at least one of the six GPRs
    is free. The hidden result pointer consumes one GPR before the scalars. -/
def mixedSseSlots (integers : Nat) (sret : Bool) : Nat :=
  if integers + (if sret then 1 else 0) < 6 then 8 else 7

def Prefix.sseSlots : Prefix → Nat
  | .none | .pairZero => 0
  | .six | .pairSix => 6
  | .seven | .pairSeven => 7
  | .eight | .pairEight => 8
  | .mixedFive => mixedSseSlots 5 false
  | .mixedSix => mixedSseSlots 6 false
  | .mixedSret => mixedSseSlots 5 true

def Prefix.twoVectors : Prefix → Bool
  | .pairZero | .pairSix | .pairSeven | .pairEight => true
  | _ => false

def prefixes : List Prefix :=
  [.none, .six, .seven, .eight, .mixedFive, .mixedSix, .mixedSret,
   .pairZero, .pairSix, .pairSeven, .pairEight]

theorem prefixes_complete (p : Prefix) : p ∈ prefixes := by cases p <;> decide

theorem prefixes_unique : prefixes.Nodup := by decide

abbrev Transition := Mode × Target × Target

def targets : List Target := [.noAvx, .avx]
def transitions : List Transition := modes.flatMap fun m => targets.flatMap fun a =>
  targets.map fun b => (m, a, b)

theorem transitions_complete (p : Transition) : p ∈ transitions := by
  rcases p with ⟨m, a, b⟩
  cases m <;> cases a <;> cases b <;> decide

theorem transitions_unique : transitions.Nodup := by decide
theorem transition_count : transitions.length = 12 := by decide

def Target.label : Target → String
  | .noAvx => "no-avx"
  | .avx => "avx"

def Carrier.label : Carrier → String
  | .sret => "sret"
  | .xmmPair => "xmm0+xmm1"
  | .ymm => "ymm0"

def caseName (p : Transition) : String :=
  p.1.label ++ "-" ++ p.2.1.label ++ "-to-" ++ p.2.2.label

/-- The translation unit fixes the IR result shape. Function-local features
    select the machine carrier for a direct result. -/
def carrier (m : Mode) (target : Target) : Carrier :=
  if m = .base then .sret else if target = .noAvx then .xmmPair else .ymm

def carriers (p : Transition) : Carrier × Carrier := (carrier p.1 p.2.1, carrier p.1 p.2.2)
/-- Scalar double prefixes take successive XMM slots. The wrapper has
    either aligned byval memory or a direct vector in IR. -/
def argumentCarrier (m : Mode) (target : Target) (pre : Prefix) : ArgCarrier :=
  if m = .base || pre.sseSlots = 8 then .stack
  else if target = .avx then .ymm pre.sseSlots
  else if pre.sseSlots = 7 then .partialStack
  else .xmmPair pre.sseSlots

abbrev ArgumentLocation := ArgCarrier × Option ArgCarrier

def argumentLabel : ArgumentLocation → String
  | (a, none) => a.label
  | (a, some b) => a.label ++ "/" ++ b.label

def argumentLocation (m : Mode) (target : Target) (pre : Prefix) : ArgumentLocation :=
  let first := argumentCarrier m target pre
  let slot := pre.sseSlots
  if !pre.twoVectors then (first, none)
  else if m = .base || slot = 8 then (first, some .stackPlus32)
  else if target = .avx then (first, some (if slot = 7 then .stack else .ymm (slot + 1)))
  else if slot = 7 then (first, some .stackPlus32)
  else if slot = 6 then (first, some .splitStack)
  else (first, some (.xmmPair (slot + 2)))

def argumentPair (p : Transition) (pre : Prefix) : ArgumentLocation × ArgumentLocation :=
  (argumentLocation p.1 p.2.1 pre, argumentLocation p.1 p.2.2 pre)

def arguments (p : Transition) : List (ArgumentLocation × ArgumentLocation) :=
  prefixes.map (argumentPair p)

theorem second_direct_argument_spills_under_local_no_avx :
    argumentLocation .avx .noAvx .pairSix = (.xmmPair 6, some .splitStack) ∧
    argumentLocation .avx .avx .pairSix = (.ymm 6, some (.ymm 7)) := ⟨rfl, rfl⟩

theorem first_partial_argument_moves_second_byval_area :
    argumentLocation .avx .noAvx .pairSeven = (.partialStack, some .stackPlus32) ∧
    argumentLocation .avx .avx .pairSeven = (.ymm 7, some .stack) := ⟨rfl, rfl⟩

def returnChanged (p : Transition) : Bool := (carriers p).1 != (carriers p).2
def argumentChanged (p : Transition) : Bool := (arguments p).any fun (a, b) => a != b
def changed (p : Transition) : Bool := returnChanged p || argumentChanged p

theorem base_argument_stack (target : Target) (pre : Prefix) :
    argumentCarrier .base target pre = .stack := rfl

theorem exhausted_argument_stack (m : Mode) (target : Target) :
    argumentCarrier m target .eight = .stack := by cases m <;> rfl

theorem one_slot_requires_partial_stack :
    argumentCarrier .avx .noAvx .seven = .partialStack := rfl

theorem two_slots_keep_both_halves_in_registers :
    argumentCarrier .avx .noAvx .six = .xmmPair 6 := rfl

theorem mixed_record_in_registers_exhausts_sse (m : Mode) (target : Target) :
    argumentCarrier m target .mixedFive = .stack := by cases m <;> rfl

theorem mixed_record_rollback_leaves_one_sse_slot :
    argumentCarrier .avx .noAvx .mixedSix = .partialStack ∧
    argumentCarrier .avx .avx .mixedSix = .ymm 7 := ⟨rfl, rfl⟩

theorem hidden_result_pointer_rolls_back_mixed_record :
    mixedSseSlots 5 false = 8 ∧ mixedSseSlots 5 true = 7 := ⟨rfl, rfl⟩

theorem hidden_result_pointer_exposes_local_target_change :
    argumentCarrier .avx .noAvx .mixedSret = .partialStack ∧
    argumentCarrier .avx .avx .mixedSret = .ymm 7 := ⟨rfl, rfl⟩

theorem translation_unit_alone_insufficient_for_argument :
    ¬ Exact (fun p : Transition => p.1) argumentChanged := by
  intro h
  cases h.same_label (.avx, .noAvx, .noAvx) (.avx, .noAvx, .avx) rfl

theorem attributes_alone_insufficient_for_argument :
    ¬ Exact (fun p : Transition => p.2) argumentChanged := by
  intro h
  cases h.same_label (.base, .noAvx, .avx) (.avx, .noAvx, .avx) rfl

theorem argument_carriers_sufficient : Exact arguments argumentChanged :=
  ⟨fun xs => xs.any fun (a, b) => a != b, fun _ => rfl⟩

def native (p : Transition) : List Nat := if changed p then [97, 59, 90, 81] else [97, 59, 90, 81, 9, 23, 44, 51, 96, 91, 45, 66, 73]

theorem translation_unit_without_attributes_insufficient :
    ¬ Exact (fun p : Transition => p.1) changed := by
  intro h
  cases h.same_label (.avx, .noAvx, .noAvx) (.avx, .noAvx, .avx) rfl

theorem attributes_without_translation_unit_insufficient :
    ¬ Exact (fun p : Transition => p.2) changed := by
  intro h
  cases h.same_label (.base, .noAvx, .avx) (.avx, .noAvx, .avx) rfl

theorem carriers_sufficient : Exact carriers returnChanged :=
  ⟨fun (a, b) => a != b, fun _ => rfl⟩

def joint (p : Transition) : (Carrier × Carrier) × List (ArgumentLocation × ArgumentLocation) × Bool × List Nat :=
  (carriers p, arguments p, changed p, native p)

def representative (p : Transition) : Transition :=
  if p.1 = .base then (.base, .noAvx, .noAvx) else (.avx, p.2)

def representatives : List Transition :=
  transitions.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 5 := by decide

theorem representative_complete (p : Transition) : representative p ∈ representatives := by
  rcases p with ⟨m, a, b⟩
  cases m <;> cases a <;> cases b <;> decide

theorem pressure_representative_exact (pre : Prefix) (p q : Transition)
    (pressure : pre = .six ∨ pre = .seven ∨ pre = .mixedSix ∨ pre = .mixedSret) :
    argumentPair p pre = argumentPair q pre ↔ representative p = representative q := by
  rcases p with ⟨m, a, b⟩
  rcases q with ⟨n, c, d⟩
  rcases pressure with rfl | rfl | rfl | rfl <;>
    cases m <;> cases a <;> cases b <;> cases n <;> cases c <;> cases d <;> decide

theorem representative_exact (p q : Transition) :
    joint p = joint q ↔ representative p = representative q := by
  rcases p with ⟨m, a, b⟩
  rcases q with ⟨n, c, d⟩
  cases m <;> cases a <;> cases b <;> cases n <;> cases c <;> cases d <;> decide

theorem minimum_joint (qs : List Transition)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) : representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxVectorTargetReturn
