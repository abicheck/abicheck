import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardContention

open AbiLean.HiddenContracts

/-- Whether the replacement bypasses the guard, and whether the calls overlap. -/
abbrev Profile := Bool × Bool

def profiles : List Profile :=
  [false, true].flatMap fun bypass => [false, true].map fun overlap => (bypass, overlap)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨bypass, overlap⟩
  cases bypass <;> cases overlap <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "bypass" else "wait") ++ "-" ++ (if p.2 then "overlap" else "serial")

def early (p : Profile) : Bool := p.1 && p.2

def second (p : Profile) : Int := if early p then -1 else 73

/-- Zero records that the real acquisition did not grant another initializer.
    Minus one records that the second caller took no acquisition path. -/
def secondGuard (p : Profile) : Int := if !p.1 && p.2 then 0 else -1

def runtime (p : Profile) : List Int :=
  [73, second p, 73, 1, secondGuard p, if early p then 1 else 0]

def broken (p : Profile) : Bool := runtime p != runtime (false, p.2)

theorem serial_rebuild_compatible (bypass : Bool) :
    runtime (bypass, false) = runtime (false, false) := by
  cases bypass <;> rfl

theorem static_reports_miss_contention : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (false, true) (true, true) rfl

theorem second_guard_alone_insufficient : ¬ Exact secondGuard broken := by
  intro h
  cases h.same_label (false, false) (true, true) rfl

inductive Probe
  | secondResult | secondGuardResult | returnedBeforeRelease
  deriving DecidableEq

def observe (p : Profile) : Probe → Int
  | .secondResult => second p
  | .secondGuardResult => secondGuard p
  | .returnedBeforeRelease => if early p then 1 else 0

def schedule : List Probe := [.secondResult]

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun results => results == [-1], ?_⟩
  intro ⟨bypass, overlap⟩
  cases bypass <;> cases overlap <;> rfl

theorem minimum_schedule (qs : List Probe) (exact : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases exact.same_label (false, true) (true, true) rfl
  | cons _ _ => simp [schedule]

def representative (p : Profile) : Profile := if p.2 then p else (false, false)

def representatives : List Profile := [(false, false), (false, true), (true, true)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨bypass, overlap⟩
  cases bypass <;> cases overlap <;> decide

theorem representative_exact (p q : Profile) :
    runtime p = runtime q ↔ representative p = representative q := by
  rcases p with ⟨b, o⟩
  rcases q with ⟨c, u⟩
  cases b <;> cases o <;> cases c <;> cases u <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, runtime q = runtime p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨b, o⟩
      cases b <;> cases o <;> first | rfl | exact False.elim ((by decide : _ ∉ representatives) member)
    have equal := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equal.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardContention
