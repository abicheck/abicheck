import AbiLean.SysvCxxGuardNeededVersion

namespace AbiLean.SysvCxxGuardUnversionedNeed

open AbiLean.HiddenContracts

inductive Shape
  | retained | plain | plainMissing | emptyRequired | emptyOther
  deriving DecidableEq

def shapes : List Shape := [.retained, .plain, .plainMissing, .emptyRequired, .emptyOther]

abbrev Profile := Shape × Bool × SysvCxxGuardNeededVersion.Rescue

def profiles : List Profile :=
  shapes.flatMap fun s => [false, true].flatMap fun l =>
    SysvCxxGuardNeededVersion.rescues.map fun r => (s, l, r)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨s, l, r⟩
  cases s <;> cases l <;> cases r <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def Shape.label : Shape → String
  | .retained => "retained"
  | .plain => "plain"
  | .plainMissing => "plain-missing"
  | .emptyRequired => "empty-required"
  | .emptyOther => "empty-other"

def caseName (p : Profile) : String :=
  p.1.label ++ (if p.2.1 then "-lazy-" else "-now-") ++ p.2.2.label

def hasVersionDefinitions (p : Profile) : Bool :=
  p.1 == .retained || p.1 == .emptyRequired || p.1 == .emptyOther

def hasRequestedNode (p : Profile) : Bool :=
  p.1 == .retained || p.1 == .emptyRequired

def projected (p : Profile) : SysvCxxGuardNeededVersion.Profile :=
  (match p.1 with
   | .plainMissing => .hole
   | .emptyOther => .removed
   | _ => .retained, p.2)

def runtime (p : Profile) : List Int := SysvCxxGuardNeededVersion.runtime (projected p)

def startupWarning (p : Profile) : Bool := !hasVersionDefinitions p

def startup (p : Profile) : List Int :=
  if SysvCxxGuardNeededVersion.removedNode (projected p) then [0, 1, -1, 0]
  else if p.1 == .plainMissing then [1, 3, -1, 1]
  else [1, 0, 17, if startupWarning p then 1 else 0]

def broken (p : Profile) : Bool := SysvCxxGuardNeededVersion.broken (projected p)

theorem plain_preserves_call (lazy : Bool) (rescue : SysvCxxGuardNeededVersion.Rescue) :
    runtime (.plain, lazy, rescue) = runtime (.retained, lazy, rescue) := by
  cases lazy <;> cases rescue <;> rfl

theorem empty_required_preserves_call (lazy : Bool) (rescue : SysvCxxGuardNeededVersion.Rescue) :
    runtime (.emptyRequired, lazy, rescue) = runtime (.retained, lazy, rescue) := by
  cases lazy <;> cases rescue <;> rfl

theorem plain_startup_warns_and_executes :
    startup (.plain, true, .none) = [1, 0, 17, 1] := rfl

theorem bare_node_loss_insufficient :
    ¬ Exact (fun p => !hasRequestedNode p)
      (fun p => (runtime p)[1]? == some 1) := by
  intro h
  cases h.same_label (.plain, true, .none) (.emptyOther, true, .none) rfl

theorem version_table_and_node_suffice_for_node_gate :
    Exact (fun p => (hasVersionDefinitions p, hasRequestedNode p))
      (fun p => (runtime p)[1]? == some 1) := by
  refine ⟨fun (hasTable, hasNode) => hasTable && !hasNode, ?_⟩
  intro ⟨s, l, r⟩
  cases s <;> cases l <;> cases r <;> rfl

theorem call_completion_suffices :
    Exact (fun p => SysvCxxGuardNeededVersion.callSucceeds (projected p)) broken :=
  by
    refine ⟨not, ?_⟩
    intro ⟨s, l, r⟩
    cases s <;> cases l <;> cases r <;> rfl

def joint (p : Profile) : Shape × List Int × List Int := (p.1, runtime p, startup p)

def representative (p : Profile) : Profile :=
  (p.1, (SysvCxxGuardNeededVersion.representative (projected p)).2)

def representatives : List Profile := profiles.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 17 := by decide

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
  rcases q with ⟨t, m, u⟩
  constructor
  · intro h
    have same : s = t := congrArg Prod.fst h
    subst t
    revert h
    cases s <;> cases l <;> cases r <;> cases m <;> cases u <;> decide
  · intro h
    have same : s = t := congrArg Prod.fst h
    subst t
    revert h
    cases s <;> cases l <;> cases r <;> cases m <;> cases u <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardUnversionedNeed
