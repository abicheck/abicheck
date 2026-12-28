import AbiLean.SysvCxxGuardWeakScope

namespace AbiLean.SysvCxxGuardMixedScope

open AbiLean.HiddenContracts

/-- Left and right weakened bindings, first-load visibility, load order, and call order. -/
abbrev Profile := Bool × Bool × Bool × Bool × Bool

def profiles : List Profile :=
  [false, true].flatMap fun l => [false, true].flatMap fun r =>
    [false, true].flatMap fun g => [false, true].flatMap fun d =>
      [false, true].map fun c => (l, r, g, d, c)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨l, r, g, d, c⟩
  cases l <;> cases r <;> cases g <;> cases d <;> cases c <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def bindingName (weak : Bool) := if weak then "weak" else "unique"

def caseName (p : Profile) : String :=
  bindingName p.1 ++ "-" ++ bindingName p.2.1 ++
    (if p.2.2.1 then "-global" else "-local") ++
    (if p.2.2.2.1 then "-load-right" else "-load-left") ++
    (if p.2.2.2.2 then "-right-first" else "-left-first")

def scope (p : Profile) : SysvCxxGuardWeakScope.Profile := (p.1 || p.2.1, p.2.2)

def sharedGuard (p : Profile) := SysvCxxGuardWeakScope.shared (scope p)

def relocatedGuards (p : Profile) : List Nat :=
  let first := if sharedGuard p then p.2.2.2.1 else p.2.2.2.2
  let second := if sharedGuard p then p.2.2.2.1 else !p.2.2.2.2
  [SysvCxxGuardWeakScope.asNat (sharedGuard p),
   SysvCxxGuardWeakScope.asNat first, SysvCxxGuardWeakScope.asNat second]

def runtime (p : Profile) : List Nat :=
  SysvCxxGuardWeakScope.runtime (scope p) ++ relocatedGuards p

def released (p : Profile) : Profile := (false, false, p.2.2)

def broken (p : Profile) : Bool := runtime p != runtime (released p)

def bindingFindings (p : Profile) : Bool × Bool := (p.1, p.2.1)

theorem left_finding_and_scope_insufficient :
    ¬ Exact (fun p : Profile => (p.1, p.2.2.1)) broken := by
  intro h
  cases h.same_label (false, false, false, false, false) (false, true, false, false, false) rfl

theorem right_finding_and_scope_insufficient :
    ¬ Exact (fun p : Profile => (p.2.1, p.2.2.1)) broken := by
  intro h
  cases h.same_label (false, false, false, false, false) (true, false, false, false, false) rfl

theorem findings_and_scope_suffice :
    Exact (fun p => (bindingFindings p, p.2.2.1)) broken := by
  refine ⟨fun ((l, r), g) => (l || r) && !g, ?_⟩
  intro ⟨l, r, g, d, c⟩
  cases l <;> cases r <;> cases g <;> cases d <;> cases c <;> rfl

theorem guard_relocation_suffices : Exact sharedGuard broken := by
  refine ⟨not, ?_⟩
  intro ⟨l, r, g, d, c⟩
  cases l <;> cases r <;> cases g <;> cases d <;> cases c <;> rfl

def joint (p : Profile) : (Bool × Bool) × List Nat := (bindingFindings p, runtime p)

theorem runtime_prefix (p : Profile) :
    (runtime p).take 10 = SysvCxxGuardWeakScope.runtime (scope p) := by
  rcases p with ⟨l, r, g, d, c⟩
  cases l <;> cases r <;> cases g <;> cases d <;> cases c <;> decide

theorem joint_distinguishes (p q : Profile) (h : joint p = joint q) : p = q := by
  have left := congrArg (fun x : (Bool × Bool) × List Nat => x.1.1) h
  have right := congrArg (fun x : (Bool × Bool) × List Nat => x.1.2) h
  have trace := congrArg (fun x : (Bool × Bool) × List Nat => x.2.take 10) h
  change (runtime p).take 10 = (runtime q).take 10 at trace
  rw [runtime_prefix, runtime_prefix] at trace
  change p.1 = q.1 at left
  change p.2.1 = q.2.1 at right
  have bit : (scope p).1 = (scope q).1 := by
    change (p.1 || p.2.1) = (q.1 || q.2.1)
    rw [left, right]
  have same := SysvCxxGuardWeakScope.joint_distinguishes (scope p) (scope q) (Prod.ext bit trace)
  have options := congrArg (fun x : SysvCxxGuardWeakScope.Profile => x.2) same
  exact Prod.ext left (Prod.ext right options)

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxGuardMixedScope
