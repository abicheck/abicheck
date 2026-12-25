import AbiLean.ApiBasis.Layout.Interface

/-!
# Two edits in one release

A release makes several edits. When no use of a client depends on two of them,
its outcome is the worse of the two single outcomes, for every interface, every
pair of edits and every client (`independent_edits`). So only edits that some use
depends on together need a computed outcome of their own (`Pairs`): there the
second edit can break what each alone keeps, or undo what the first did.
-/
namespace AbiLean.ApiBasis

def OldClient.worse : OldClient → OldClient → OldClient
  | .keeps, .keeps => .keeps
  | _, _ => .breaks

/-- A source that is rejected prints nothing, so rejection is worse than another
result. -/
def Rebuilt.worse : Rebuilt → Rebuilt → Rebuilt
  | .rejects, _ | _, .rejects => .rejects
  | .differs, _ | _, .differs => .differs
  | .accepts, .accepts => .accepts

theorem OldClient.worse_keeps (a b : OldClient) :
    a.worse b = .keeps ↔ a = .keeps ∧ b = .keeps := by
  cases a <;> cases b <;> simp [worse]

/-- What a function gives at one point after the edits `a`, `b` and both: at most
one of the two changes it, and both together give what that one gives. -/
def Apart {α : Type} (old a b both : α) : Prop :=
  (a = old ∧ both = b) ∨ (b = old ∧ both = a)

section Compiler
variable {ρ : Type} [DecidableEq ρ] {υ : Type}

theorem rebuilt_rejects_iff (us : List υ) (old new : υ → Option ρ) :
    rebuilt (us.map old) (us.map new) = .rejects ↔ ∃ u ∈ us, new u = none := by
  unfold rebuilt
  by_cases h : (us.map new).any Option.isNone = true
  · simp only [h, if_true, true_iff]
    obtain ⟨x, hx, hn⟩ := List.any_eq_true.mp h
    obtain ⟨u, hu, rfl⟩ := List.mem_map.mp hx
    exact ⟨u, hu, by simpa using hn⟩
  · constructor
    · intro r
      simp only [h] at r
      split at r <;> first | contradiction | (split at r <;> contradiction)
    · rintro ⟨u, hu, hn⟩
      exact absurd (List.any_eq_true.mpr ⟨new u, List.mem_map.mpr ⟨u, hu, rfl⟩, by simp [hn]⟩) h

theorem rebuilt_accepts_iff (us : List υ) (old new : υ → Option ρ)
    (valid : ∀ u ∈ us, old u ≠ none) :
    rebuilt (us.map old) (us.map new) = .accepts ↔ ∀ u ∈ us, new u = old u := by
  constructor
  · intro r
    unfold rebuilt at r
    split at r
    · cases r
    · split at r
      · rename_i _ same
        intro u hu
        exact (List.map_inj_left.mp same u hu).symm
      · cases r
  · intro same
    have e : us.map new = us.map old := List.map_congr_left same
    rw [e]
    apply same_results_accept
    rw [List.any_eq_false]
    intro x hx
    obtain ⟨u, hu, rfl⟩ := List.mem_map.mp hx
    simpa [Option.isNone_iff_eq_none] using valid u hu

/-- Every use changed by at most one edit: the source fares as under the worse. -/
theorem rebuilt_apart (us : List υ) (old a b both : υ → Option ρ)
    (valid : ∀ u ∈ us, old u ≠ none)
    (apart : ∀ u ∈ us, Apart (old u) (a u) (b u) (both u)) :
    rebuilt (us.map old) (us.map both) =
      (rebuilt (us.map old) (us.map a)).worse (rebuilt (us.map old) (us.map b)) := by
  have rej := rebuilt_rejects_iff us old
  have acc := fun n => rebuilt_accepts_iff us old n valid
  have r : rebuilt (us.map old) (us.map both) = .rejects ↔
      rebuilt (us.map old) (us.map a) = .rejects ∨
        rebuilt (us.map old) (us.map b) = .rejects := by
    rw [rej, rej, rej]
    constructor
    · rintro ⟨u, hu, hn⟩
      rcases apart u hu with ⟨-, h⟩ | ⟨-, h⟩
      · exact .inr ⟨u, hu, h ▸ hn⟩
      · exact .inl ⟨u, hu, h ▸ hn⟩
    · rintro (⟨u, hu, hn⟩ | ⟨u, hu, hn⟩) <;> refine ⟨u, hu, ?_⟩ <;>
        rcases apart u hu with ⟨h, h'⟩ | ⟨h, h'⟩
      · exact absurd (h ▸ hn) (valid u hu)
      · exact h' ▸ hn
      · exact h' ▸ hn
      · exact absurd (h ▸ hn) (valid u hu)
  have k : rebuilt (us.map old) (us.map both) = .accepts ↔
      rebuilt (us.map old) (us.map a) = .accepts ∧
        rebuilt (us.map old) (us.map b) = .accepts := by
    rw [acc, acc, acc]
    constructor
    · intro same
      constructor <;> intro u hu <;> have s := same u hu <;>
        rcases apart u hu with ⟨h, h'⟩ | ⟨h, h'⟩ <;> simp_all
    · rintro ⟨sa, sb⟩ u hu
      rcases apart u hu with ⟨-, h⟩ | ⟨-, h⟩
      · exact h.trans (sb u hu)
      · exact h.trans (sa u hu)
  generalize rebuilt (us.map old) (us.map both) = x at r k ⊢
  generalize rebuilt (us.map old) (us.map a) = y at r k ⊢
  generalize rebuilt (us.map old) (us.map b) = z at r k ⊢
  cases x <;> cases y <;> cases z <;> simp_all [Rebuilt.worse]

end Compiler

namespace Interface
variable {δ : Type} (I : Interface δ)

/-- **The composition law.** `a` and `b` are the release after each edit alone,
`both` after the two. If each answer a client holds, and each use it compiles, is
changed by at most one of them, the outcome for that client is the worse one. -/
theorem independent_edits (o a b both : δ) (us : List I.Use) (sound : I.Sound o us)
    (valid : ∀ u ∈ us, I.run o u ≠ none)
    (held : ∀ u ∈ us, ∀ k ∈ I.holds o u,
      Apart (I.provides o k.1) (I.provides a k.1) (I.provides b k.1) (I.provides both k.1))
    (used : ∀ u ∈ us, Apart (I.run o u) (I.run a u) (I.run b u) (I.run both u)) :
    I.old o both us = (I.old o a us).worse (I.old o b us) ∧
      I.new o both us = (I.new o a us).worse (I.new o b us) := by
  refine ⟨?_, rebuilt_apart us (I.run o) (I.run a) (I.run b) (I.run both) valid used⟩
  have keeps : I.old o both us = .keeps ↔ I.old o a us = .keeps ∧ I.old o b us = .keeps := by
    rw [I.old_keeps_iff, I.old_keeps_iff, I.old_keeps_iff]
    constructor
    · intro h
      constructor <;> intro u hu k hk <;> have s := sound u hu k hk <;>
        have n := h u hu k hk <;> rcases held u hu k hk with ⟨e, e'⟩ | ⟨e, e'⟩ <;>
        simp_all
    · rintro ⟨ha, hb⟩ u hu k hk
      rcases held u hu k hk with ⟨-, e⟩ | ⟨-, e⟩
      · exact e.trans (hb u hu k hk)
      · exact e.trans (ha u hu k hk)
  generalize I.old o both us = x at keeps ⊢
  generalize I.old o a us = y at keeps ⊢
  generalize I.old o b us = z at keeps ⊢
  cases x <;> cases y <;> cases z <;> simp_all [OldClient.worse]

/-- An edit that changes no answer and no result is not seen beside another:
a renamed parameter, a respelled type, an added declaration. -/
theorem silent_edit (o a b both : δ) (us : List I.Use) (sound : I.Sound o us)
    (valid : ∀ u ∈ us, I.run o u ≠ none)
    (provides : ∀ k, I.provides a k = I.provides o k ∧ I.provides both k = I.provides b k)
    (run : ∀ u ∈ us, I.run a u = I.run o u ∧ I.run both u = I.run b u) :
    I.old o both us = I.old o b us ∧ I.new o both us = I.new o b us := by
  have law := I.independent_edits o a b both us sound valid
    (fun u _ k _ => .inl (provides k.1)) (fun u hu => .inl (run u hu))
  have ka : I.old o a us = .keeps :=
    I.same_library_keeps o a (fun k => (provides k).1) us sound
  have aa : I.new o a us = .accepts :=
    I.same_results_accept o a us (fun u hu => (run u hu).1)
      (fun u hu => Option.isSome_iff_ne_none.mpr (valid u hu))
  rw [law.1, law.2, ka, aa]
  constructor
  · cases I.old o b us <;> rfl
  · cases I.new o b us <;> rfl

/-- Two kinds of declaration in one release, and no use of both. -/
def beside {ε : Type} (J : Interface ε) : Interface (δ × ε) where
  Use := I.Use ⊕ J.Use
  Key := I.Key ⊕ J.Key
  Answer := I.Answer ⊕ J.Answer
  Result := I.Result ⊕ J.Result
  holds := fun d u => match u with
    | .inl u => (I.holds d.1 u).map fun k => (.inl k.1, .inl k.2)
    | .inr u => (J.holds d.2 u).map fun k => (.inr k.1, .inr k.2)
  provides := fun d k => match k with
    | .inl k => (I.provides d.1 k).map .inl
    | .inr k => (J.provides d.2 k).map .inr
  run := fun d u => match u with
    | .inl u => (I.run d.1 u).map .inl
    | .inr u => (J.run d.2 u).map .inr

/-- **Edits of two declarations that share no use are independent**, whatever
the declarations are and whatever each edit does. -/
theorem separate_declarations {ε : Type} (J : Interface ε) (o a : δ) (p b : ε)
    (us : List (I.beside J).Use) (sound : (I.beside J).Sound (o, p) us)
    (valid : ∀ u ∈ us, (I.beside J).run (o, p) u ≠ none) :
    (I.beside J).old (o, p) (a, b) us =
        ((I.beside J).old (o, p) (a, p) us).worse ((I.beside J).old (o, p) (o, b) us) ∧
      (I.beside J).new (o, p) (a, b) us =
        ((I.beside J).new (o, p) (a, p) us).worse ((I.beside J).new (o, p) (o, b) us) := by
  apply independent_edits (I.beside J) (o, p) (a, p) (o, b) (a, b) us sound valid
  · intro u _ k _
    cases h : k.1 with
    | inl x => exact .inr ⟨rfl, rfl⟩
    | inr x => exact .inl ⟨rfl, rfl⟩
  · intro u _
    cases u with
    | inl x => exact .inr ⟨rfl, rfl⟩
    | inr x => exact .inl ⟨rfl, rfl⟩

end Interface

end AbiLean.ApiBasis
