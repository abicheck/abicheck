import AbiLean.HiddenContracts
import AbiLean.SysvCxxTlsHookVersions

namespace AbiLean.SysvCxxTlsWeakNeed

open AbiLean.HiddenContracts
open AbiLean.SysvCxxTlsHookVersions (Provider caseName)

inductive Variant
  | ordinary (provider : Provider)
  | withoutRegistration
  deriving DecidableEq
abbrev Profile := Variant × Bool × Bool

def variants : List Variant :=
  SysvCxxTlsHookVersions.providers.map Variant.ordinary ++ [.withoutRegistration]

def profiles : List Profile :=
  variants.flatMap fun p => [false, true].flatMap fun n => [false, true].map fun w => (p, n, w)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨p, n, w⟩
  cases p with
  | ordinary p => cases p <;> cases n <;> cases w <;> decide
  | withoutRegistration => cases n <;> cases w <;> decide

theorem profiles_unique : profiles.Nodup := by decide
theorem profile_count : profiles.length = 20 := by decide

def variantName : Variant → String
  | .ordinary p => caseName p
  | .withoutRegistration => "legacy-without-registration"

def clientName (p : Profile) : String :=
  (if p.2.1 then "weak-need" else "hard-need") ++
    (if p.2.2 then "-weak-import" else "-strong-import")

def topology : Variant → Provider
  | .ordinary p => p
  | .withoutRegistration => .releasedDefault

def nodeRejected (p : Profile) : Bool := topology p.1 == .missingNode && !p.2.1

def runtime (p : Profile) : List Int :=
  let warned : Int := if topology p.1 == .missingNode && p.2.1 then 1 else 0
  if nodeRejected p then [1, -1, -1, -1, 0]
  else if topology p.1 == .missingNode || topology p.1 == .missingBinding then
    if p.2.2 then [0, 0, 0, 0, warned] else [127, -1, -1, -1, warned]
  else [0, 83, 83, if p.1 == .withoutRegistration then 0 else 1, 0]

def broken (p : Profile) : Bool := runtime p != [0, 83, 83, 1, 0]

theorem version_gate_l0_sufficient :
    Exact (fun p => (topology p.1 == .missingNode, p.2.1)) nodeRejected :=
  ⟨fun (missing, weakNeed) => missing && !weakNeed, fun _ => rfl⟩

theorem version_node_alone_insufficient :
    ¬ Exact (fun p => topology p.1 == .missingNode) nodeRejected := by
  intro h
  cases h.same_label (.ordinary .missingNode, false, true) (.ordinary .missingNode, true, true) rfl

theorem requirement_flag_alone_insufficient :
    ¬ Exact (fun p => p.2.1) nodeRejected := by
  intro h
  cases h.same_label (.ordinary .releasedDefault, false, true)
    (.ordinary .missingNode, false, true) rfl

theorem admission_allows_missing_weak_hook :
    runtime (.ordinary .missingNode, true, true) = [0, 0, 0, 0, 1] := rfl

theorem admission_leaves_strong_hook_requirement :
    runtime (.ordinary .missingNode, true, false) = [127, -1, -1, -1, 1] := rfl

theorem topology_and_access_values_insufficient :
    ¬ Exact (fun p => (topology p.1, p.2.1, p.2.2, (runtime p).take 3)) broken := by
  intro h
  cases h.same_label (.ordinary .releasedDefault, true, true) (.withoutRegistration, true, true) rfl

theorem worker_teardown_sufficient : Exact (fun p => (runtime p)[3]?) broken := by
  refine ⟨fun v => v != some 1, ?_⟩
  intro ⟨p, n, w⟩
  cases p with
  | ordinary p => cases p <;> cases n <;> cases w <;> rfl
  | withoutRegistration => cases n <;> cases w <;> rfl

def defaultValue (v : Variant) : Int := if topology v == .releasedDefault then 83 else 97

inductive Probe
  | client (weakNeed weakImport : Bool)
  | defaultLookup

def observe (v : Variant) : Probe → List Int
  | .client n w => runtime (v, n, w)
  | .defaultLookup => [defaultValue v]

def schedule : List Probe := [.client false true, .defaultLookup]
def trace (v : Variant) (qs : List Probe) : List (List Int) := qs.map (observe v)
def Distinguishes (qs : List Probe) : Prop :=
  ∀ p q, trace p qs = trace q qs → p = q

theorem schedule_distinguishes : Distinguishes schedule := by
  intro p q
  cases p <;> cases q
  · rename_i p q
    cases p <;> cases q <;> decide
  · rename_i p
    cases p <;> decide
  · rename_i q
    cases q <;> decide
  · decide

theorem schedule_minimum (qs : List Probe) (h : Distinguishes qs) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h (.ordinary .releasedDefault) (.ordinary .newDefault) rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | client n w =>
        cases n <;> cases w <;> cases h (.ordinary .releasedDefault) (.ordinary .newDefault) rfl
      | defaultLookup => cases h (.ordinary .releasedDefault) (.withoutRegistration) rfl
    | cons _ _ => simp [schedule]

end AbiLean.SysvCxxTlsWeakNeed
