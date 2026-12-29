import AbiLean.SysvCxxGuardNeededVersion

namespace AbiLean.SysvCxxGuardWeakNeed

open AbiLean.HiddenContracts
open AbiLean.SysvCxxGuardNeededVersion (Shape shapes)

abbrev Profile := Shape × Bool × Bool × Bool

def profiles : List Profile :=
  shapes.flatMap fun s => [false, true].flatMap fun n => [false, true].flatMap fun i =>
    [false, true].map fun r => (s, n, i, r)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨s, n, i, r⟩
  cases s <;> cases n <;> cases i <;> cases r <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  p.1.label ++ (if p.2.1 then "/weak-need" else "/hard-need") ++
    (if p.2.2.1 then "-weak-import" else "-strong-import") ++
    (if p.2.2.2 then "/rescue" else "/none")

def nodeRejected (p : Profile) : Bool := p.1 == .removed && !p.2.1

def runtime (p : Profile) : List Int :=
  if nodeRejected p then [0, 1, -1, -1]
  else if p.2.2.2 then [1, 0, 41, 2]
  else if p.1 == .retained then [1, 0, 17, 1]
  else if p.2.2.1 then [1, 0, 91, -1]
  else [0, 2, -1, -1]

def released (p : Profile) : Profile := (.retained, p.2)
def broken (p : Profile) : Bool := runtime p != runtime (released p)

theorem version_gate_metadata_suffices :
    Exact (fun p => (p.1 == .removed, p.2.1)) nodeRejected :=
  ⟨fun (missing, weakNeed) => missing && !weakNeed, fun _ => rfl⟩

theorem weak_import_does_not_skip_gate (rescue : Bool) :
    runtime (.removed, false, true, rescue) = [0, 1, -1, -1] := by
  cases rescue <;> rfl

theorem weak_need_does_not_resolve_strong_import :
    runtime (.removed, true, false, false) = [0, 2, -1, -1] := rfl

theorem weak_import_allows_null_fallback :
    runtime (.removed, true, true, false) = [1, 0, 91, -1] := rfl

theorem version_and_binding_insufficient :
    ¬ Exact (fun p => (p.1, p.2.1, p.2.2.1)) broken := by
  intro h
  cases h.same_label (.removed, true, true, false) (.removed, true, true, true) rfl

theorem cached_result_suffices :
    Exact (fun p => ((runtime (released p))[2]?, (runtime p)[2]?)) broken := by
  refine ⟨fun (baseline, measured) => measured != baseline, ?_⟩
  intro ⟨s, n, i, r⟩
  cases s <;> cases n <;> cases i <;> cases r <;> rfl

def joint (p : Profile) : Shape × Bool × Bool × List Int :=
  (p.1, p.2.1, p.2.2.1, runtime p)

def representative (p : Profile) : Profile :=
  (p.1, p.2.1, p.2.2.1, p.2.2.2 && !nodeRejected p)

def representatives : List Profile := profiles.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 22 := by decide

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨s, n, i, r⟩
  cases s <;> cases n <;> cases i <;> cases r <;> decide

theorem representative_preserves_compatibility (p : Profile) :
    broken (representative p) = broken p := by
  rcases p with ⟨s, n, i, r⟩
  cases s <;> cases n <;> cases i <;> cases r <;> rfl

theorem representative_exact (p q : Profile) :
    joint p = joint q ↔ representative p = representative q := by
  rcases p with ⟨s, n, i, r⟩
  rcases q with ⟨t, m, j, u⟩
  constructor
  · intro h
    have hs : s = t := congrArg Prod.fst h
    have hn : n = m := congrArg (fun x : Shape × Bool × Bool × List Int => x.2.1) h
    have hi : i = j := congrArg (fun x : Shape × Bool × Bool × List Int => x.2.2.1) h
    subst t
    subst m
    subst j
    revert h
    cases s <;> cases n <;> cases i <;> cases r <;> cases u <;> decide
  · intro h
    have hs : s = t := congrArg Prod.fst h
    have hn : n = m := congrArg (fun x : Profile => x.2.1) h
    have hi : i = j := congrArg (fun x : Profile => x.2.2.1) h
    subst t
    subst m
    subst j
    revert h
    cases s <;> cases n <;> cases i <;> cases r <;> cases u <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) : representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardWeakNeed
