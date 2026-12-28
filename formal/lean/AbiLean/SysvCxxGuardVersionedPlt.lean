import AbiLean.SysvCxxGuardLazyPlt

namespace AbiLean.SysvCxxGuardVersionedPlt

open AbiLean.HiddenContracts

inductive Exports
  | hidden | wrong | matching | dual
  deriving DecidableEq

def exports : List Exports := [.hidden, .wrong, .matching, .dual]

def Exports.label : Exports → String
  | .hidden => "hidden"
  | .wrong => "wrong"
  | .matching => "matching"
  | .dual => "dual"

/-- The late version definitions, global visibility, and initial PLT binding path. -/
abbrev Profile := Exports × Bool × SysvCxxGuardLazyPlt.Mode

def profiles : List Profile :=
  exports.flatMap fun e => [false, true].flatMap fun g =>
    SysvCxxGuardLazyPlt.modes.map fun m => (e, g, m)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨e, g, m⟩
  cases e <;> cases g <;> cases m <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  p.1.label ++ (if p.2.1 then "-global-" else "-local-") ++ p.2.2.label

def providesSeed1 (p : Profile) : Bool := p.1 == .matching || p.1 == .dual

def nameFinding (p : Profile) : Bool := p.1 != .hidden

def changedLookup (p : Profile) : SysvCxxGuardLazyPlt.Profile :=
  (providesSeed1 p, p.2)

def defaultResult (p : Profile) : Int :=
  match p.1 with
  | .hidden => -1
  | .matching => 41
  | .wrong | .dual => 73

def seed1 (p : Profile) : Int := if providesSeed1 p then 41 else -1

def seed2 (p : Profile) : Int := if p.1 == .wrong || p.1 == .dual then 73 else -1

def runtime (p : Profile) : List Int :=
  SysvCxxGuardLazyPlt.runtime (changedLookup p) ++ [defaultResult p, seed1 p, seed2 p]

/-- Compatibility is for the retained consumer call path. The explicit late
    handle lookups are diagnostics and are excluded from the comparison. -/
def broken (p : Profile) : Bool := SysvCxxGuardLazyPlt.broken (changedLookup p)

def unresolved (p : Profile) := SysvCxxGuardLazyPlt.unresolved (changedLookup p)

theorem name_visibility_and_slot_insufficient :
    ¬ Exact (fun p => (nameFinding p, p.2.1, unresolved p)) broken := by
  intro h
  cases h.same_label (.wrong, true, .lazyCold) (.dual, true, .lazyCold) rfl

theorem default_visibility_and_slot_insufficient :
    ¬ Exact (fun p => (defaultResult p, p.2.1, unresolved p)) broken := by
  intro h
  cases h.same_label (.wrong, true, .lazyCold) (.dual, true, .lazyCold) rfl

theorem requested_version_visibility_and_slot_suffice :
    Exact (fun p => (providesSeed1 p, p.2.1, unresolved p)) broken := by
  refine ⟨fun (m, g, u) => m && g && u, ?_⟩
  intro ⟨e, g, m⟩
  cases e <;> cases g <;> cases m <;> rfl

theorem cached_result_suffices : Exact (fun p => SysvCxxGuardLazyPlt.cached (changedLookup p)) broken := by
  refine ⟨fun result => result == 41, ?_⟩
  intro ⟨e, g, m⟩
  cases e <;> cases g <;> cases m <;> rfl

theorem no_observation_insufficient : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (.wrong, true, .lazyCold) (.dual, true, .lazyCold) rfl

def joint (p : Profile) : Bool × List Int := (nameFinding p, runtime p)

theorem joint_distinguishes (p q : Profile) : joint p = joint q → p = q := by
  rcases p with ⟨e, g, m⟩
  rcases q with ⟨a, b, n⟩
  cases e <;> cases g <;> cases m <;> cases a <;> cases b <;> cases n <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxGuardVersionedPlt
