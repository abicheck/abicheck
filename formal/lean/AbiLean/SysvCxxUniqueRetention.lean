import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxUniqueRetention

open AbiLean.HiddenContracts

/-- The static's binding is GNU unique, and the old client resolves it before closing. -/
abbrev Profile := Bool × Bool

def profiles : List Profile :=
  [true, false].flatMap fun unique => [false, true].map fun touch => (unique, touch)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨u, t⟩
  cases u <;> cases t <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "unique" else "weak") ++ (if p.2 then "-lookup" else "-load-only")

def retained (p : Profile) : Bool := p.1 && p.2

def runtime (p : Profile) : List Nat :=
  [if p.2 then 17 else 0, if retained p then 1 else 0, if retained p then 43 else 17]

def broken (p : Profile) : Bool := runtime p != runtime (true, p.2)

def l0 (p : Profile) : Bool := !p.1

theorem l0_alone_insufficient : ¬ Exact l0 broken := by
  intro h
  cases h.same_label (false, false) (false, true) rfl

theorem lookup_with_l0_suffices : Exact (fun p => (l0 p, p.2)) broken := by
  refine ⟨fun (lost, lookup) => lost && lookup, ?_⟩
  intro ⟨u, t⟩
  cases u <;> cases t <;> rfl

theorem matched_residency_probe_suffices :
    Exact (fun p => (retained (true, p.2), retained p)) broken := by
  refine ⟨fun (a, b) => a != b, ?_⟩
  intro ⟨u, t⟩
  cases u <;> cases t <;> rfl

def joint (p : Profile) : Bool × List Nat := (l0 p, runtime p)

theorem joint_distinguishes (p q : Profile) : joint p = joint q → p = q := by
  rcases p with ⟨a, b⟩
  rcases q with ⟨c, d⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxUniqueRetention
