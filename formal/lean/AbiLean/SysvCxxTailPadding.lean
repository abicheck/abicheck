import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxTailPadding

open AbiLean.HiddenContracts

/-- Reuse by inheritance and by a potentially overlapping member. -/
abbrev Profile := Bool × Bool

def released : Profile := (true, true)

def profiles : List Profile :=
  [true, false].flatMap fun b => [true, false].map fun m => (b, m)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨b, m⟩
  cases b <;> cases m <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  "base-" ++ (if p.1 then "reuse" else "separate") ++
  "-member-" ++ (if p.2 then "reuse" else "separate")

inductive Query
  | base | member
  deriving DecidableEq

def geometry : Nat × Nat := (16, 16)

def offset (p : Profile) : Query → Nat
  | .base => if p.1 then 1 else 8
  | .member => if p.2 then 1 else 8

def schedule : List Query := [.base, .member]

def sample (qs : List Query) (p : Profile) : List Nat := qs.map (offset p)

def breaks (p : Profile) : Bool := p != released

theorem geometry_insufficient : ¬ Exact (fun _ : Profile => geometry) breaks := by
  intro h
  cases h.same_label released (false, true) rfl

theorem binary_projection_insufficient : ¬ Exact (fun _ : Profile => ()) breaks := by
  intro h
  cases h.same_label released (true, false) rfl

theorem schedule_exact : Exact (sample schedule) breaks := by
  refine ⟨fun xs => xs != sample schedule released, ?_⟩
  intro ⟨b, m⟩
  cases b <;> cases m <;> rfl

theorem schedule_minimum (qs : List Query) (h : Exact (sample qs) breaks) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label released (false, true) rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | base => cases h.same_label released (true, false) rfl
      | member => cases h.same_label released (false, true) rfl
    | cons _ _ => simp [schedule]

/-- The L2 projection retains the moved payload fields independently. -/
def moved (p : Profile) : Bool × Bool := (!p.1, !p.2)

theorem l2_projection_suffices : Exact moved breaks := by
  refine ⟨fun (b, m) => b || m, ?_⟩
  intro ⟨b, m⟩
  cases b <;> cases m <;> rfl

theorem diagnostics_distinguish (p q : Profile) : moved p = moved q → p = q := by
  rcases p with ⟨a, b⟩
  rcases q with ⟨c, d⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem diagnostics_minimum (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, moved p = moved q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  have eq := diagnostics_distinguish p q same
  exact eq.symm ▸ member

end AbiLean.SysvCxxTailPadding
