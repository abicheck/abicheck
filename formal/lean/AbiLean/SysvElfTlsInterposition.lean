import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvElfTlsInterposition

open AbiLean.HiddenContracts

inductive Mode
  | ordinary | functions | symbolic
  deriving DecidableEq

inductive Order
  | leftFirst | rightFirst
  deriving DecidableEq

abbrev Profile := Mode × Mode

def modes : List Mode := [.ordinary, .functions, .symbolic]

def profiles : List Profile := modes.flatMap fun l => modes.map fun r => (l, r)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨l, r⟩
  cases l <;> cases r <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def name : Mode → String
  | .ordinary => "default"
  | .functions => "functions"
  | .symbolic => "symbolic"

def caseName (p : Profile) : String := name p.1 ++ "-" ++ name p.2

def localBinding (m : Mode) : Bool := m == .symbolic

/-- The trailing library uses its own definition only when bound locally. -/
def split (p : Profile) : Order → Bool
  | .leftFirst => localBinding p.2
  | .rightFirst => localBinding p.1

def native (p : Profile) (o : Order) : List Nat :=
  if split p o then [0, 17, 29, 41, 59] else
    let seed := if o = .leftFirst then 17 else 29
    [1, seed, seed, 59, 59]

def trace (qs : List Order) (p : Profile) := qs.map (native p)

def schedule : List Order := [.leftFirst, .rightFirst]

def binaryFlags (p : Profile) : Bool × Bool :=
  (localBinding p.1, localBinding p.2)

def broken (p : Profile) : Bool := split p .leftFirst || split p .rightFirst

theorem binary_suffices : Exact binaryFlags broken := by
  refine ⟨fun (l, r) => r || l, ?_⟩
  intro _
  rfl

theorem binary_flags_capture_schedule (p q : Profile) :
    binaryFlags p = binaryFlags q ↔ trace schedule p = trace schedule q := by
  rcases p with ⟨l, r⟩
  rcases q with ⟨m, n⟩
  cases l <;> cases r <;> cases m <;> cases n <;> decide

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun traces => traces.any (fun t => t.head? == some 0), ?_⟩
  intro ⟨l, r⟩
  cases l <;> cases r <;> rfl

theorem schedule_minimum (qs : List Order) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label (.ordinary, .ordinary) (.symbolic, .ordinary) rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | leftFirst =>
        cases h.same_label (.ordinary, .ordinary) (.symbolic, .ordinary) (by decide)
      | rightFirst =>
        cases h.same_label (.ordinary, .ordinary) (.ordinary, .symbolic) (by decide)
    | cons _ _ => simp [schedule]

def canonical (m : Mode) : Mode := if localBinding m then .symbolic else .ordinary

def representative (p : Profile) : Profile := (canonical p.1, canonical p.2)

def representatives : List Profile :=
  [(.ordinary, .ordinary), (.ordinary, .symbolic), (.symbolic, .ordinary), (.symbolic, .symbolic)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨l, r⟩
  cases l <;> cases r <;> decide

theorem representative_exact (p q : Profile) :
    trace schedule p = trace schedule q ↔ representative p = representative q := by
  rw [← binary_flags_capture_schedule]
  rcases p with ⟨l, r⟩
  rcases q with ⟨m, n⟩
  cases l <;> cases r <;> cases m <;> cases n <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, trace schedule q = trace schedule p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨l, r⟩
      cases l <;> cases r <;> first | rfl | exact False.elim ((by decide : _ ∉ representatives) member)
    have equivalent := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equivalent.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvElfTlsInterposition
