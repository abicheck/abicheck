/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SourceProjection

/-!
# A finite complete suite for one given old environment

Every readable path ends at an integer in the finite old object tree.
A candidate path from a hidden declaration must still pass lexical
lookup. The resulting list may contain repeated uses. The verifier
needs neither a fixed depth limit nor a bound on a client's length.
-/
namespace AbiLean.HeaderPaths
open SourceProjection (Env Use Value follow lookup read verdict)

mutual
  def suffixes (v : Value) : List (List String) :=
    match v with
    | .integer _ => [[]]
    | .record fields => (candidates fields).map fun u => u.name :: u.fields
  termination_by structural v

  def candidates (e : Env) : List Use :=
    match e with
    | [] => []
    | (name,v) :: rest =>
      (suffixes v).map (fun fs => ⟨name,fs⟩) ++ candidates rest
  termination_by structural e
end

def paths (e : Env) : List Use :=
  (candidates e).filter fun u => (read e u).isSome

variable {e old new : Env} {u : Use} {us : List Use}

private theorem extend {name : String} {v : Value} {fs : List String}
    (declared : (name,v) ∈ e) (rest : fs ∈ suffixes v) :
    (⟨name,fs⟩ : Use) ∈ candidates e := by
  induction e with
  | nil => contradiction
  | cons head tail ih =>
    obtain ⟨key,obj⟩ := head
    rw [candidates,List.mem_append]
    rcases List.mem_cons.mp declared with eq | hit
    · cases eq
      exact .inl (List.mem_map.mpr ⟨_,rest,rfl⟩)
    · exact .inr (ih hit)

private theorem resolved {name : String} {fs : List String}
    (ok : read e ⟨name,fs⟩ ≠ none) :
    ∃ v, (name,v) ∈ e ∧ follow v fs ≠ none := by
  rw [SourceProjection.read] at ok
  cases hit : lookup e name with
  | none => exact (ok (by simp [hit])).elim
  | some d =>
    have mem := List.mem_of_find?_eq_some hit
    obtain ⟨rfl,_⟩ := (SourceProjection.lookup_some ..).mp hit
    exact ⟨d.2,mem,by simpa [hit] using ok⟩

private theorem candidate {name : String} {fs : List String}
    (ok : read e ⟨name,fs⟩ ≠ none) : (⟨name,fs⟩ : Use) ∈ candidates e := by
  induction fs generalizing e name with
  | nil =>
    obtain ⟨v,declared,select⟩ := resolved ok
    apply extend declared
    cases v with
    | integer => exact List.mem_cons_self ..
    | record => exact (select rfl).elim
  | cons f fs ih =>
    obtain ⟨v,declared,select⟩ := resolved ok
    apply extend declared
    cases v with
    | integer => exact (select rfl).elim
    | record members =>
      rw [suffixes]
      exact List.mem_map.mpr ⟨⟨f,fs⟩,ih (e := members) select,rfl⟩

theorem paths_iff : u ∈ paths e ↔ read e u ≠ none := by
  rw [paths,List.mem_filter,Option.isSome_iff_ne_none]
  constructor
  · exact And.right
  · intro ok
    cases u
    exact ⟨candidate ok,ok⟩

theorem valid (e : Env) : ∀ u ∈ paths e, read e u ≠ none :=
  fun _ hit => paths_iff.mp hit

/-- One actual use from a failing client suffices to reproduce its
verdict, including the priority of rejection over changed integers. -/
theorem one_use (ok : ∀ u ∈ us, read old u ≠ none)
    (bad : verdict old new us ≠ .accepts) :
    ∃ u ∈ us, u ∈ paths old ∧ verdict old new [u] = verdict old new us := by
  cases result : verdict old new us with
  | accepts => exact (bad result).elim
  | rejects =>
    obtain ⟨u,mem,absent⟩ := (ApiBasis.rebuilt_rejects_iff us _ _).mp result
    exact ⟨u,mem,paths_iff.mpr (ok u mem),
      (ApiBasis.rebuilt_rejects_iff [u] _ _).mpr ⟨u,List.mem_cons_self ..,absent⟩⟩
  | differs =>
    obtain ⟨kept,u,mem,changed⟩ := (SourceProjection.differs_iff_witness old new us ok).mp result
    refine ⟨u,mem,paths_iff.mpr (ok u mem),?_⟩
    exact (SourceProjection.differs_iff_witness old new [u]
      (by simpa using ok u mem)).mpr
        ⟨by simpa using kept u mem,u,List.mem_cons_self ..,changed⟩

/-- No previously valid client is rejected exactly when the complete
old suite still resolves. Results are allowed to change here. -/
theorem source_iff :
    verdict old new (paths old) ≠ .rejects ↔
      ∀ us, (∀ u ∈ us, read old u ≠ none) → verdict old new us ≠ .rejects := by
  constructor
  · intro suite us ok fails
    obtain ⟨u,mem,gone⟩ := (ApiBasis.rebuilt_rejects_iff us _ _).mp fails
    exact suite ((ApiBasis.rebuilt_rejects_iff (paths old) _ _).mpr
      ⟨u,paths_iff.mpr (ok u mem),gone⟩)
  · exact fun all => all _ (valid old)

/-- The same suite also characterizes exact preservation of the ordered
integer results across clients of unbounded length. -/
theorem rebuilt_iff :
    verdict old new (paths old) = .accepts ↔
      ∀ us, (∀ u ∈ us, read old u ≠ none) → verdict old new us = .accepts := by
  constructor
  · intro suite us ok
    have same := (ApiBasis.rebuilt_accepts_iff _ _ _ (valid old)).mp suite
    exact (ApiBasis.rebuilt_accepts_iff _ _ _ ok).mpr fun u hit =>
      same u (paths_iff.mpr (ok u hit))
  · exact fun all => all _ (valid old)

/-- Check clients one use at a time for any condition that permits a
preserved result. This also detects changed values hidden by a rejection
when the entire suite is run as one client. -/
theorem single_iff {P : ApiBasis.Rebuilt → Prop} (allow : P .accepts) :
    (∀ u ∈ paths old, P (verdict old new [u])) ↔
    ∀ us, (∀ u ∈ us, read old u ≠ none) → P (verdict old new us) := by
  constructor
  · intro all us ok
    by_cases same : verdict old new us = .accepts
    · rwa [same]
    obtain ⟨u,_,hit,result⟩ := one_use ok same
    rw [← result]
    exact all u hit
  · intro all u hit
    exact all [u] (by simpa using paths_iff.mp hit)

end AbiLean.HeaderPaths
