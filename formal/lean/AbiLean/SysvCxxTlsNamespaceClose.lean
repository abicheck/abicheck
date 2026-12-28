import AbiLean.PackIndexing
import AbiLean.SysvCxxTlsDlclose

namespace AbiLean.SysvCxxTlsNamespaceClose

open AbiLean.HiddenContracts

/-- Base namespace, legacy registration, DT_FLAGS_1 NODELETE, runtime NODELETE. -/
abbrev Profile := Bool × Bool × Bool × Bool

def profiles : List Profile :=
  [true, false].flatMap fun base => [true, false].flatMap fun registered =>
    [false, true].flatMap fun linked => [false, true].map fun flag => (base, registered, linked, flag)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨b, r, n, f⟩
  cases b <;> cases r <;> cases n <;> cases f <;> decide

theorem profiles_unique : profiles.Nodup := by decide
theorem profile_count : profiles.length = 16 := by decide

def runtime (p : Profile) : List Nat :=
  let (base, registered, linked, flag) := p
  let bit := if base then 1 else 0
  let permanent := linked || flag
  let observations := SysvCxxTlsDlclose.runtime
    (if base then (registered, permanent) else (false, registered || permanent))
  [bit, bit] ++ observations ++ [observations[5]?.getD 0, observations[4]?.getD 0]

def release (p : Profile) : Profile := (p.1, true, false, p.2.2.2)
def broken (p : Profile) : Bool := runtime p != runtime (release p)

def caseName (p : Profile) : String :=
  (if p.1 then "base/" else "new/") ++ SysvCxxTlsDlclose.caseName (p.2.1, p.2.2.1) ++
  (if p.2.2.2 then "/runtime-nodelete" else "/ordinary-open")

def linkedNodelete (p : Profile) : Bool := p.2.2.1

theorem linked_flag_cannot_decide_reload :
    ¬ Exact linkedNodelete (fun p => (runtime p)[8]? == some 1) := by
  intro h
  cases h.same_label (true, true, false, false) (false, true, false, false) rfl

theorem runtime_and_linker_flag_insufficient :
    ¬ Exact (fun p => (linkedNodelete p, runtime p)) broken := by
  intro h
  cases h.same_label (true, true, true, false) (true, true, true, true) rfl

theorem new_namespace_registration_after_join :
    runtime (false, true, false, false) = [0, 0, 1, 0, 0, 1, 0, 1, 1, 0] := rfl

def joint (p : Profile) : Bool × Bool × List Nat × Bool :=
  (p.1, linkedNodelete p, runtime p, broken p)

def representative (p : Profile) : Profile :=
  let (base, registered, linked, flag) := p
  if !base && (registered || linked || flag) then (false, true, linked, false)
  else if linked && !registered then (base, registered, linked, false)
  else p

def representatives : List Profile :=
  profiles.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 10 := by decide

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨b, r, n, f⟩
  cases b <;> cases r <;> cases n <;> cases f <;> decide

theorem representative_exact (p q : Profile) :
    joint p = joint q ↔ representative p = representative q := by
  rcases p with ⟨b, r, n, f⟩
  rcases q with ⟨c, s, m, g⟩
  constructor
  · intro h
    have scope : b = c := congrArg Prod.fst h
    have flag : n = m := congrArg (fun x : Bool × Bool × List Nat × Bool => x.2.1) h
    subst c
    subst m
    revert h
    cases b <;> cases n <;> cases r <;> cases f <;> cases s <;> cases g <;> decide
  · intro h
    suffices joint (representative (b, r, n, f)) = joint (representative (c, s, m, g)) by
      have same (p : Profile) : joint (representative p) = joint p := by
        rcases p with ⟨b, r, n, f⟩
        cases b <;> cases r <;> cases n <;> cases f <;> rfl
      simpa only [same] using this
    exact congrArg joint h

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxTlsNamespaceClose
