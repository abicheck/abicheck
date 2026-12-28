import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxUniqueStatic

open AbiLean.HiddenContracts

/-- The two GNU unique binding bits and the separate-namespace bit. -/
abbrev Profile := Bool × Bool × Bool

def profiles : List Profile :=
  [true, false].flatMap fun left => [true, false].flatMap fun right =>
    [false, true].map fun separate => (left, right, separate)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨l, r, n⟩
  cases l <;> cases r <;> cases n <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def bindingName (unique : Bool) : String := if unique then "unique" else "weak"

def caseName (p : Profile) : String :=
  bindingName p.1 ++ "-" ++ bindingName p.2.1 ++
  (if p.2.2 then "-separate" else "-same")

def shared (p : Profile) : Bool := p.1 && p.2.1 && !p.2.2

def lostBinding (p : Profile) : Bool := !p.1 || !p.2.1

def broken (p : Profile) : Bool := shared p != shared (true, true, p.2.2)

def l0 (p : Profile) : Bool × Bool := (!p.1, !p.2.1)

def runtime (p : Profile) : List Nat :=
  [if p.2.2 then 1 else 0, if shared p then 1 else 0,
    17, 17, if shared p then 59 else 41, 59]

theorem l0_exact_for_binding : Exact l0 lostBinding := ⟨fun (l, r) => l || r, fun _ => rfl⟩

theorem l0_insufficient_for_sharing : ¬ Exact l0 broken := by
  intro h
  cases h.same_label (false, true, false) (false, true, true) rfl

theorem namespace_and_binding_suffice : Exact (fun p => (l0 p, p.2.2)) broken := by
  refine ⟨fun (bits, separate) => !separate && (bits.1 || bits.2), ?_⟩
  intro ⟨a, b, c⟩
  cases a <;> cases b <;> cases c <;> rfl

theorem address_comparison_suffices :
    Exact (fun p => (shared (true, true, p.2.2), shared p)) broken :=
  ⟨fun (a, b) => b != a, fun _ => rfl⟩

def joint (p : Profile) : (Bool × Bool) × List Nat := (l0 p, runtime p)

theorem joint_distinguishes (p q : Profile) : joint p = joint q → p = q := by
  rcases p with ⟨a, b, c⟩
  rcases q with ⟨d, e, f⟩
  cases a <;> cases b <;> cases c <;> cases d <;> cases e <;> cases f <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxUniqueStatic
