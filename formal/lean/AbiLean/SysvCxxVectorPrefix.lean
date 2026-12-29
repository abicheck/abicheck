import AbiLean.SysvCxxWideVector

namespace AbiLean.SysvCxxVectorPrefix

open AbiLean.HiddenContracts
open AbiLean.SysvCxxWideVector (Mode modes registerArgument afterMixed canonical)

/-- One target mode per comparison, with independently selected old and new prefixes. -/
abbrev Transition := Mode × Bool × Bool

def transitions : List Transition :=
  modes.flatMap fun m => [false, true].flatMap fun a => [false, true].map fun b => (m, a, b)

theorem transitions_complete (p : Transition) : p ∈ transitions := by
  rcases p with ⟨m, a, b⟩
  cases m <;> cases a <;> cases b <;> decide

theorem transitions_unique : transitions.Nodup := by decide
theorem transition_count : transitions.length = 12 := by decide

def caseName (p : Transition) : String :=
  p.1.label ++ (if p.2.1 then "-mixed-to-" else "-padded-to-") ++
    (if p.2.2 then "mixed" else "padded")

/-- Six GPRs and seven SSE slots are occupied before the prefix. A padded
    double takes the final SSE slot. The mixed aggregate rolls back to memory. -/
def endpoint (mode : Mode) (mixed : Bool) : Bool × Bool :=
  let used := if mixed then (afterMixed 6 7).2 else 8
  (mixed, decide (used < 8) && registerArgument mode)

def endpoints (p : Transition) : (Bool × Bool) × (Bool × Bool) :=
  (endpoint p.1 p.2.1, endpoint p.1 p.2.2)

def tailChanged (p : Transition) : Bool := (endpoints p).1.2 != (endpoints p).2.2

def prefixChange (p : Transition) : Nat :=
  if p.2.1 == p.2.2 then 0 else if p.2.2 then 1 else 2

/-- Prefer the changed trailing placement when both arguments move. -/
def transportSlot (p : Transition) : Nat :=
  if tailChanged p then 15 else if p.2.1 != p.2.2 then 14 else 0

theorem base_reports_prefix_change :
    transportSlot (.base, false, true) = 14 ∧ transportSlot (.base, true, false) = 14 :=
  ⟨rfl, rfl⟩

theorem avx_reports_trailing_change :
    transportSlot (.avx, false, true) = 15 ∧ transportSlot (.avx, true, false) = 15 :=
  ⟨rfl, rfl⟩

def native (p : Transition) : List Nat := if p.2.1 == p.2.2 then [97, 32] else [97]

theorem same_isa_does_not_determine_trailing_transport :
    ¬ Exact (fun p : Transition => p.1) tailChanged := by
  intro h
  cases h.same_label (.avx, false, false) (.avx, false, true) rfl

theorem transition_direction_matters :
    endpoints (.avx, false, true) = ((false, false), (true, true)) ∧
      endpoints (.avx, true, false) = ((true, true), (false, false)) := ⟨rfl, rfl⟩

theorem base_tail_stays_on_stack (a b : Bool) : tailChanged (.base, a, b) = false := by
  cases a <;> cases b <;> rfl

theorem endpoint_placement_sufficient : Exact endpoints tailChanged :=
  ⟨fun (a, b) => a.2 != b.2, fun _ => rfl⟩

def joint (p : Transition) : ((Bool × Bool) × (Bool × Bool)) × Nat × Bool × Nat × List Nat :=
  (endpoints p, prefixChange p, tailChanged p, transportSlot p, native p)

def representative (p : Transition) : Transition :=
  (if !p.2.1 && !p.2.2 then .base else canonical p.1, p.2)

def representatives : List Transition :=
  transitions.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 7 := by decide

theorem representative_complete (p : Transition) : representative p ∈ representatives := by
  rcases p with ⟨m, a, b⟩
  cases m <;> cases a <;> cases b <;> decide

theorem representative_exact (p q : Transition) :
    joint p = joint q ↔ representative p = representative q := by
  rcases p with ⟨m, a, b⟩
  rcases q with ⟨n, c, d⟩
  cases m <;> cases n <;> cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem minimum_joint (qs : List Transition)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) : representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

/-- With six GPRs in use, a non-trivial padded record has its invisible
    pointer on the stack and leaves the last SSE slot available. -/
def destructorCaseName (p : Transition) : String :=
  p.1.label ++ (if p.2.1 then "-destructor-to-" else "-padded-to-") ++
    (if p.2.2 then "destructor" else "padded")

def destructorTransportSlot (p : Transition) : Nat := if tailChanged p then 15 else 0

def destructorJoint (p : Transition) : ((Bool × Bool) × (Bool × Bool)) × Nat × Nat × List Nat :=
  (endpoints p, prefixChange p, destructorTransportSlot p, native p)

theorem destructor_moves_tail_only_with_avx :
    destructorTransportSlot (.avx, false, true) = 15 ∧
      destructorTransportSlot (.base, false, true) = 0 :=
  ⟨rfl, rfl⟩

theorem destructor_change_retains_prefix_finding_without_avx :
    prefixChange (.base, false, true) = 1 ∧ prefixChange (.base, true, false) = 2 :=
  ⟨rfl, rfl⟩

theorem destructor_representative_exact (p q : Transition) :
    destructorJoint p = destructorJoint q ↔ representative p = representative q := by
  rcases p with ⟨m, a, b⟩
  rcases q with ⟨n, c, d⟩
  cases m <;> cases n <;> cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem destructor_minimum_joint (qs : List Transition)
    (covers : ∀ p, ∃ q ∈ qs, destructorJoint q = destructorJoint p) :
    representatives.length ≤ qs.length := by
  apply minimum_joint qs
  intro p
  obtain ⟨q, hq, same⟩ := covers p
  exact ⟨q, hq, (representative_exact q p).mpr ((destructor_representative_exact q p).mp same)⟩

/- The live comparator checks this classification against all 64 availability
   profiles of a breaking AVX prefix edit and its compatible control. Both
   builds supply ELF. The six flags below name the supplemental artifacts. -/
structure InputProfile where
  oldDwarf : Bool
  oldHeaders : Bool
  oldBuild : Bool
  newDwarf : Bool
  newHeaders : Bool
  newBuild : Bool
  deriving DecidableEq

def minimumPrefixInputs : InputProfile := ⟨false, true, true, false, true, true⟩

def exactPrefixProfiles : List InputProfile :=
  [minimumPrefixInputs, ⟨true, true, true, false, true, true⟩,
    ⟨false, true, true, true, true, true⟩, ⟨true, true, true, true, true, true⟩]

def Includes (available required : InputProfile) : Prop :=
  (required.oldDwarf = true → available.oldDwarf = true) ∧
  (required.oldHeaders = true → available.oldHeaders = true) ∧
  (required.oldBuild = true → available.oldBuild = true) ∧
  (required.newDwarf = true → available.newDwarf = true) ∧
  (required.newHeaders = true → available.newHeaders = true) ∧
  (required.newBuild = true → available.newBuild = true)

/-- The exact diagnostic and compatible control are preserved precisely when
    the available artifacts include the proposed minimum. -/
theorem exact_prefix_inputs (p : InputProfile) :
    p ∈ exactPrefixProfiles ↔ Includes p minimumPrefixInputs := by
  unfold Includes
  rcases p with ⟨d, h, b, d', h', b'⟩
  cases d <;> cases h <;> cases b <;> cases d' <;> cases h' <;> cases b' <;> decide

theorem minimum_prefix_inputs :
    minimumPrefixInputs ∈ exactPrefixProfiles ∧
      ∀ p ∈ exactPrefixProfiles, Includes p minimumPrefixInputs :=
  ⟨by decide, fun p hp => (exact_prefix_inputs p).mp hp⟩

end AbiLean.SysvCxxVectorPrefix
