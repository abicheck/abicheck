/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataBound

/-!
# Finite representative installations for any family of candidates

Each choice supplies one data DSO (or its absence) for both calls.
A cover preserves the entire set of possible observations, so it works
for existential and universal properties of one observation. Existence
is classical. No algorithm for picking representatives of an arbitrary
predicate on files is required or obtained.
-/
namespace AbiLean.DataCover
open DataFiles DataAgreement DataBound
open RelayFiles (File)
open FiniteViews (Views)

abbrev Choices := Option File → Prop

def Emits (h : Host) (enc : Event → Nat) (c : Option File) (i : Nat) :=
  ∃ e, Seen h c e ∧ enc e = i

def Covers (h : Host) (xs : Choices) (enc : Event → Nat) (ss : List (Option File)) :=
  (∀ s ∈ ss, xs s) ∧
  ∀ i, Views (Emits h enc) xs i → Views (Emits h enc) (· ∈ ss) i

variable {h : Host} {xs : Choices} {enc : Event → Nat} {ss : List (Option File)}
  {n : Nat} {i : Nat}

theorem choose (xs : Choices) (bound : ∀ e, Attained h e → enc e < n) :
    ∃ ss, ss.length ≤ n ∧ Covers h xs enc ss := by
  obtain ⟨ss,len,sub,cover⟩ := FiniteViews.choose_views (Emits h enc) xs (List.range n)
  refine ⟨ss,by simpa using len,sub,?_⟩
  rintro _ ⟨c,inXs,e,seen,rfl⟩
  exact cover _ (List.mem_range.mpr (bound e ⟨c,seen⟩)) ⟨c,inXs,e,seen,rfl⟩

theorem choose_full (h : Host) (xs : Choices) :
    ∃ ss, ss.length ≤ 2^32+3 ∧ Covers h xs code ss :=
  choose xs (fun _ hit => code_lt hit)

theorem choose_status (h : Host) (xs : Choices) :
    ∃ ss, ss.length ≤ 19 ∧ Covers h xs statusCode ss :=
  choose xs (fun e _ => statusCode_lt e)

/-- The chosen candidates preserve the actual observations whenever
the encoding distinguishes them. This also proves reflection. -/
theorem Covers.views {α : Type} (cover : Covers h xs enc ss) (view : Event → α)
    (faithful : ∀ a b, Attained h a → Attained h b → enc a = enc b → view a = view b)
    (v : α) :
    (∃ c e, xs c ∧ Seen h c e ∧ view e = v) ↔
    (∃ c ∈ ss, ∃ e, Seen h c e ∧ view e = v) := by
  constructor
  · rintro ⟨c,e,choice,seen,rfl⟩
    obtain ⟨s,hit,t,w,eq⟩ := cover.2 _ ⟨c,choice,e,seen,rfl⟩
    exact ⟨s,hit,t,w,faithful t e ⟨s,w⟩ ⟨c,seen⟩ eq⟩
  · rintro ⟨s,hit,e,seen,rfl⟩
    exact ⟨s,e,cover.1 s hit,seen,rfl⟩

theorem Covers.full (cover : Covers h xs code ss) (e : Event) :
    Views (Seen h) xs e ↔ Views (Seen h) (· ∈ ss) e := by
  simpa [Views] using cover.views id (fun _ _ a b eq => code_injective a b eq) e

theorem Covers.exits (cover : Covers h xs statusCode ss) (v : Event ⊕ Nat) :
    (∃ c e, xs c ∧ Seen h c e ∧ status e = v) ↔
    (∃ c ∈ ss, ∃ e, Seen h c e ∧ status e = v) :=
  cover.views status (fun _ _ a b => (statusCode_iff a b).mp) v

/-- Every attainable code needs a different concrete candidate. -/
theorem lower (onto : ∀ j < n, Views (Emits h enc) xs j)
    (cover : Covers h xs enc ss) : n ≤ ss.length := by
  let observe := fun c => (inspect h c).map enc
  have bound : ((List.range n).map some).length ≤ (ss.map observe).length := by
    apply FiniteViews.cardinality
    · exact List.pairwise_map.mpr ((List.nodup_range (n := n)).imp (fun ne eq => ne (Option.some.inj eq)))
    intro z mem
    obtain ⟨j,lt,rfl⟩ := List.mem_map.mp mem
    obtain ⟨s,hit,t,w,eq⟩ := cover.2 _ (onto j (List.mem_range.mp lt))
    exact List.mem_map.mpr ⟨s,hit,by simp [observe,w.checked,eq]⟩
  simpa using bound

end AbiLean.DataCover
