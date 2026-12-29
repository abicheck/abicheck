import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxTlsHook

open AbiLean.HiddenContracts

/-- Dynamic initialization and retention of the exported Itanium hook. -/
abbrev Profile := Bool × Bool

def released : Profile := (true, true)

def profiles : List Profile :=
  [true, false].flatMap fun d => [true, false].map fun e => (d, e)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨d, e⟩
  cases d <;> cases e <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "dynamic" else "constant") ++ "-" ++ (if p.2 then "hook" else "no-hook")

def linkFailure (p : Profile) : Bool := !p.2

def weakFailure (p : Profile) : Bool := p.1 && !p.2

def weakFirst (p : Profile) : Nat := if weakFailure p then 0 else 83

def outcome (p : Profile) : Bool × Bool := (linkFailure p, weakFailure p)

theorem l0_exact_for_required_binding : Exact Prod.snd linkFailure :=
  ⟨Bool.not, fun _ => rfl⟩

theorem l0_binding_insufficient_for_weak_init : ¬ Exact Prod.snd weakFailure := by
  intro h
  cases h.same_label (true, false) (false, false) rfl

def representative (p : Profile) : Profile := if p.2 then released else p

def representatives : List Profile := [(true, true), (true, false), (false, false)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨d, e⟩
  cases d <;> cases e <;> decide

theorem preserves_outcome (p : Profile) : outcome (representative p) = outcome p := by
  rcases p with ⟨d, e⟩
  cases d <;> cases e <;> rfl

theorem representative_exact (p q : Profile) :
    outcome p = outcome q ↔ representative p = representative q := by
  rcases p with ⟨d, e⟩
  rcases q with ⟨f, g⟩
  cases d <;> cases e <;> cases f <;> cases g <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, outcome q = outcome p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨d, e⟩
      cases d <;> cases e <;> first | rfl | exact False.elim ((by decide : (false, true) ∉ representatives) member)
    have equivalent := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equivalent.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxTlsHook
