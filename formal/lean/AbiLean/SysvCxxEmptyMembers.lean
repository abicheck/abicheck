import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxEmptyMembers

open AbiLean.HiddenContracts

/-- Repetition of the empty type and application of the fixed adjacent swap. -/
abbrev Profile := Bool × Bool

def profiles : List Profile :=
  [true, false].flatMap fun r => [false, true].map fun s => (r, s)

theorem complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨r, s⟩
  cases r <;> cases s <;> decide

theorem unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "repeated" else "distinct") ++ "-" ++
    (if p.2 then "swapped" else "ordered")

def geometry : List Nat := [4, 4, 0]

def addresses (p : Profile) : Nat × Nat :=
  if p.1 then if p.2 then (1, 0) else (0, 1) else (0, 0)

def releasedAddresses (p : Profile) : Nat × Nat := addresses (p.1, false)

def binaryBreak (p : Profile) : Bool := releasedAddresses p != addresses p

def rejectsReleasedInitializer (p : Profile) : Bool := p.2

def leftProbe (p : Profile) : Nat × Nat := ((releasedAddresses p).1, (addresses p).1)

theorem single_left_probe_suffices : Exact leftProbe binaryBreak := by
  refine ⟨fun (a, b) => a != b, ?_⟩
  intro ⟨r, s⟩
  cases r <;> cases s <;> rfl

theorem geometry_alone_insufficient : ¬ Exact (fun _ : Profile => geometry) binaryBreak := by
  intro h
  cases h.same_label (true, false) (true, true) rfl

theorem l0_alone_insufficient_for_initializer :
    ¬ Exact (fun _ : Profile => ()) rejectsReleasedInitializer := by
  intro h
  cases h.same_label (false, false) (false, true) rfl

/-- No change, source-only initializer rejection, or a field-offset break. -/
def diagnosticClass (p : Profile) : Fin 3 :=
  if binaryBreak p then 2 else if p.2 then 1 else 0

theorem l2_decides_addresses : Exact diagnosticClass binaryBreak := by
  refine ⟨fun d => d == 2, ?_⟩
  intro ⟨r, s⟩
  cases r <;> cases s <;> rfl

theorem l2_decides_released_initializer :
    Exact diagnosticClass rejectsReleasedInitializer := by
  refine ⟨fun d => d != 0, ?_⟩
  intro ⟨r, s⟩
  cases r <;> cases s <;> rfl

def joint (p : Profile) : (Nat × Nat) × (Nat × Nat) × Fin 3 :=
  (releasedAddresses p, addresses p, diagnosticClass p)

theorem joint_distinguishes (p q : Profile) : joint p = joint q → p = q := by
  rcases p with ⟨r, s⟩
  rcases q with ⟨t, u⟩
  cases r <;> cases s <;> cases t <;> cases u <;> decide

theorem joint_minimum (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxEmptyMembers
