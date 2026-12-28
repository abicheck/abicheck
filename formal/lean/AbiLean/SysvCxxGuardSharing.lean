import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardSharing

open AbiLean.HiddenContracts

/-- The right guard is local, the right DSO is in another namespace, calls are right-first. -/
abbrev Profile := Bool × Bool × Bool

def profiles : List Profile :=
  [false, true].flatMap fun localGuard => [false, true].flatMap fun separate =>
    [false, true].map fun rightFirst => (localGuard, separate, rightFirst)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨l, s, r⟩
  cases l <;> cases s <;> cases r <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "local" else "unique") ++ (if p.2.1 then "-separate" else "-same") ++
    (if p.2.2 then "-right-first" else "-left-first")

def storageShared (p : Profile) : Bool := !p.2.1

def secondInitializes (p : Profile) : Bool := p.1 || p.2.1

def exportedGuardRemoved (p : Profile) : Bool := p.1

def asNat (b : Bool) : Nat := if b then 1 else 0

def runtime (p : Profile) : List Nat :=
  let first := if p.2.2 then 29 else 17
  let second := if p.2.2 then 17 else 29
  let firstAfter := if secondInitializes p && storageShared p then second else first
  let secondValue := if secondInitializes p then second else first
  [asNat p.2.1, asNat (storageShared p), first, firstAfter, secondValue,
    1, asNat (secondInitializes p)]

def prior (p : Profile) : Profile := (false, p.2)

def broken (p : Profile) : Bool := runtime p != runtime (prior p)

theorem same_storage_can_initialize_twice :
    storageShared (true, false, false) = true ∧
    secondInitializes (true, false, false) = true := by decide

theorem l0_exact_for_guard_export : Exact exportedGuardRemoved (fun p => p.1) :=
  ⟨id, fun _ => rfl⟩

theorem l0_insufficient_for_runtime : ¬ Exact exportedGuardRemoved broken := by
  intro h
  cases h.same_label (true, false, false) (true, true, false) rfl

theorem namespace_alone_insufficient : ¬ Exact (fun p : Profile => p.2.1) broken := by
  intro h
  cases h.same_label (false, false, false) (true, false, false) rfl

theorem l0_and_namespace_suffice : Exact (fun p => (exportedGuardRemoved p, p.2.1)) broken := by
  refine ⟨fun (removed, separate) => removed && !separate, ?_⟩
  intro ⟨l, s, r⟩
  cases l <;> cases s <;> cases r <;> rfl

theorem second_initialization_change_suffices :
    Exact (fun p => (secondInitializes (prior p), secondInitializes p)) broken := by
  refine ⟨fun (old, new) => old != new, ?_⟩
  intro ⟨l, s, r⟩
  cases l <;> cases s <;> cases r <;> rfl

def joint (p : Profile) : Bool × List Nat := (exportedGuardRemoved p, runtime p)

theorem joint_distinguishes (p q : Profile) : joint p = joint q → p = q := by
  rcases p with ⟨l, s, r⟩
  rcases q with ⟨k, t, w⟩
  cases l <;> cases s <;> cases r <;> cases k <;> cases t <;> cases w <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxGuardSharing
