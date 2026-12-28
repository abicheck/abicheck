import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxMixedBases

open AbiLean.HiddenContracts

abbrev Profile := Bool × Bool

def profiles : List Profile :=
  [true, false].flatMap fun shared => [false, true].map fun swap => (shared, swap)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨a, b⟩
  cases a <;> cases b <;> decide

def caseName (p : Profile) : String :=
  (if p.1 then "shared" else "distinct") ++ "-" ++ (if p.2 then "swapped" else "ordered")

def shape : List Nat := [16, 16]

/-- Carrier base, empty base, and derived payload. -/
def offsets (p : Profile) : List Nat :=
  if p.1 then if p.2 then [4, 0, 8] else [0, 4, 4] else [0, 0, 4]

def oldOffsets (p : Profile) : List Nat := offsets (p.1, false)

def broken (p : Profile) : Bool := offsets p != oldOffsets p

def carrier (p : Profile) : Nat := (offsets p).headD 0

theorem carrier_suffices : Exact carrier broken := by
  refine ⟨fun n => n != 0, ?_⟩
  intro ⟨s, w⟩
  cases s <;> cases w <;> rfl

theorem shape_insufficient : ¬ Exact (fun _ : Profile => shape) broken := by
  intro h
  cases h.same_label (true, false) (true, true) rfl

/-- Normalize report records to the base order and the layout findings. -/
def reportKey (p : Profile) : Bool × Bool := (p.2, broken p)

theorem l2_suffices : Exact reportKey broken := ⟨Prod.snd, fun _ => rfl⟩

def audited (p : Profile) : List Nat × List Nat × (Bool × Bool) :=
  (oldOffsets p, offsets p, reportKey p)

theorem audited_injective (p q : Profile) : audited p = audited q → p = q := by
  rcases p with ⟨a, b⟩
  rcases q with ⟨c, d⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem minimum_audit (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, audited p = audited q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs (by decide)
  intro p _
  obtain ⟨q, hq, same⟩ := covers p
  exact (audited_injective p q same).symm ▸ hq

end AbiLean.SysvCxxMixedBases
