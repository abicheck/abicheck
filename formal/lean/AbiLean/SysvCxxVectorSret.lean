import AbiLean.SysvCxxWideVector

namespace AbiLean.SysvCxxVectorSret

open AbiLean.HiddenContracts
open AbiLean.SysvCxxWideVector (Mode modes registerArgument afterMixed canonical)

/-- Same-target comparison with independent old and new result call traits. -/
abbrev Transition := Mode × Bool × Bool

def transitions : List Transition :=
  modes.flatMap fun m => [false, true].flatMap fun a => [false, true].map fun b => (m, a, b)

theorem transitions_complete (p : Transition) : p ∈ transitions := by
  rcases p with ⟨m, a, b⟩
  cases m <;> cases a <;> cases b <;> decide

theorem transitions_unique : transitions.Nodup := by decide
theorem transition_count : transitions.length = 12 := by decide

def caseName (p : Transition) : String :=
  p.1.label ++ (if p.2.1 then "-sret-to-" else "-direct-to-") ++
    (if p.2.2 then "sret" else "direct")

/-- The two values denote the used GPRs and SSE slots after the mixed record.
    Five explicit integer arguments precede it and sret uses one GPR. -/
def occupied (sret : Bool) : Nat × Nat := afterMixed (if sret then 6 else 5) 7

theorem direct_result_allows_mixed_registers : occupied false = (6, 8) := rfl

theorem hidden_result_releases_sse_slot : occupied true = (6, 7) := rfl

/-- The bits denote a hidden result pointer, mixed byval memory and a wide
    register argument, respectively. -/
def endpoint (mode : Mode) (sret : Bool) : Bool × Bool × Bool :=
  (sret, sret, decide ((occupied sret).2 < 8) && registerArgument mode)

def endpoints (p : Transition) : (Bool × Bool × Bool) × (Bool × Bool × Bool) :=
  (endpoint p.1 p.2.1, endpoint p.1 p.2.2)

def resultChanged (p : Transition) : Bool := p.2.1 != p.2.2

def vectorChanged (p : Transition) : Bool := (endpoints p).1.2.2 != (endpoints p).2.2.2

def argumentSlot (p : Transition) : Nat :=
  if vectorChanged p then 14 else if resultChanged p then 13 else 0

theorem base_reports_mixed_argument : argumentSlot (.base, false, true) = 13 := rfl

theorem avx_reports_wide_argument : argumentSlot (.avx, false, true) = 14 := rfl

def native (p : Transition) : List Nat := if resultChanged p then [97] else [97, 133]

theorem hidden_result_without_avx_preserves_vector_stack :
    endpoints (.base, false, true) = ((false, false, false), (true, true, false)) := rfl

theorem hidden_result_with_avx_moves_vector :
    endpoints (.avx, false, true) = ((false, false, false), (true, true, true)) := rfl

theorem isa_alone_does_not_determine_vector_change :
    ¬ Exact (fun p : Transition => p.1) vectorChanged := by
  intro h
  cases h.same_label (.avx, false, false) (.avx, false, true) rfl

theorem placements_suffice_for_vector_change : Exact endpoints vectorChanged :=
  ⟨fun (old, new) => old.2.2 != new.2.2, fun _ => rfl⟩

def joint (p : Transition) :
    ((Bool × Bool × Bool) × (Bool × Bool × Bool)) × Bool × Bool × Nat × List Nat :=
  (endpoints p, resultChanged p, vectorChanged p, argumentSlot p, native p)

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

end AbiLean.SysvCxxVectorSret
