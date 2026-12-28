import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardWeakScope

open AbiLean.HiddenContracts

/-- Weak binding, global first load, right loaded first, and right called first. -/
abbrev Profile := Bool × Bool × Bool × Bool

def profiles : List Profile :=
  [false, true].flatMap fun w => [false, true].flatMap fun g =>
    [false, true].flatMap fun l => [false, true].map fun c => (w, g, l, c)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨w, g, l, c⟩
  cases w <;> cases g <;> cases l <;> cases c <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "weak" else "unique") ++ (if p.2.1 then "-global" else "-local") ++
    (if p.2.2.1 then "-load-right" else "-load-left") ++
    (if p.2.2.2 then "-right-first" else "-left-first")

def shared (p : Profile) : Bool := p.2.1 || !p.1

def asNat (b : Bool) : Nat := if b then 1 else 0

def runtime (p : Profile) : List Nat :=
  let first := if p.2.2.2 then 29 else 17
  let next := if p.2.2.2 then 17 else 29
  let firstOwner := if shared p then p.2.2.1 else p.2.2.2
  let nextOwner := if shared p then p.2.2.1 else !p.2.2.2
  [asNat p.2.1, asNat p.2.2.1, asNat (shared p), first, first,
    if shared p then first else next, 1, asNat (!shared p), asNat firstOwner, asNat nextOwner]

def released (p : Profile) : Profile := (false, p.2)

def broken (p : Profile) : Bool := runtime p != runtime (released p)

/-- L0 keeps the lost-unique finding. L2 preserves it outside the header-scoped findings. -/
def bindingFinding (p : Profile) : Bool := p.1

theorem l0_exact_for_weakening : Exact bindingFinding (fun p => p.1) :=
  ⟨id, fun _ => rfl⟩

theorem binding_alone_insufficient : ¬ Exact bindingFinding broken := by
  intro h
  cases h.same_label (true, false, false, false) (true, true, false, false) rfl

theorem main_l2_findings_and_scope_insufficient :
    ¬ Exact (fun p : Profile => ((), p.2.1)) broken := by
  intro h
  cases h.same_label (false, false, false, false) (true, false, false, false) rfl

theorem binding_and_scope_suffice : Exact (fun p => (bindingFinding p, p.2.1)) broken := by
  refine ⟨fun (weak, isGlobal) => weak && !isGlobal, ?_⟩
  intro ⟨w, g, l, c⟩
  cases w <;> cases g <;> cases l <;> cases c <;> rfl

theorem shared_storage_suffices : Exact shared broken := by
  refine ⟨not, ?_⟩
  intro ⟨w, g, l, c⟩
  cases w <;> cases g <;> cases l <;> cases c <;> rfl

def joint (p : Profile) : Bool × List Nat := (bindingFinding p, runtime p)

theorem joint_distinguishes (p q : Profile) : joint p = joint q → p = q := by
  rcases p with ⟨w, g, l, c⟩
  rcases q with ⟨a, b, u, v⟩
  cases w <;> cases g <;> cases l <;> cases c <;>
    cases a <;> cases b <;> cases u <;> cases v <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxGuardWeakScope
