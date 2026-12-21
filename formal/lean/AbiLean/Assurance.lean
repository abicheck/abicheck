import AbiLean.FieldOffset

/- The verifier's mathematical core, after matching, source reconciliation,
   exposure and decoding. Equality includes the two directed offsets.
   The caller supplies one row per matched field. -/
namespace AbiLean.Assurance

def known (e : FieldEvidence) := e.oldOff.isSome && e.newOff.isSome

def accept (es claims : List FieldEvidence) : Bool :=
  !es.isEmpty && es.all known && claims.isPerm (findings es)

theorem exact_counts (es cs : List FieldEvidence) :
    accept es cs = true ↔ es ≠ [] ∧ (∀ e ∈ es, known e = true) ∧
      ∀ e, cs.count e = (findings es).count e := by
  simp [accept, List.isPerm_iff, List.perm_iff_count, List.all_eq_true, and_assoc]

theorem sound {es cs : List FieldEvidence} (h : accept es cs = true)
    (old new : Layout) (pad : Nat) (unique : NamesUnique new)
    (facts : ∀ e ∈ es, EvSound e old new) (e : FieldEvidence) (member : e ∈ cs) :
    SomeConsumerBroken .exposed old new pad := by
  have perm := List.perm_iff_count.mpr ((exact_counts es cs).mp h).2.2
  have pair := List.mem_filter.mp (perm.mem_iff.mp member)
  exact emitsBreaking_sound .exposed e old new pad (facts e pair.1) unique
    (by simp [emitsBreaking, pair.2])

theorem complete {es : List FieldEvidence} (ne : es ≠ [])
    (present : ∀ e ∈ es, known e = true) :
    accept es (findings es) = true :=
  (exact_counts _ _).mpr ⟨ne, present, fun _ => rfl⟩

theorem positive {es : List FieldEvidence} (h : accept es [] = true) :
    ∀ e ∈ es, ∃ n, e.oldOff = some n ∧ e.newOff = some n := by
  obtain ⟨_, present, counts⟩ := (exact_counts es []).mp h
  intro e he
  have none : fires e ≠ true := by
    intro yes
    have hm : e ∈ findings es := List.mem_filter.mpr ⟨he, yes⟩
    have absent : e ∈ ([] : List FieldEvidence) := (List.perm_iff_count.mpr counts).mem_iff.mpr hm
    cases absent
  have k := present e he
  cases e with
  | mk name a b =>
    cases a <;> cases b <;> simp_all [known, fires]

-- A composition obligation must hold for every intermediate state.
structure Edit (α : Type) where
  requires : α → Prop
  run : α → α

def compose {α : Type} (a b : Edit α) : Edit α :=
  ⟨fun s => a.requires s ∧ b.requires (a.run s), fun s => b.run (a.run s)⟩

def preserves {α β : Type} (view : α → β) (edit : Edit α) :=
  ∀ s, edit.requires s → view (edit.run s) = view s

theorem compose_preserves {α β : Type} {view : α → β} {a b : Edit α}
    (ha : preserves view a) (hb : preserves view b) :
    preserves view (compose a b) := by
  intro s h
  exact (hb (a.run s) h.2).trans (ha s h.1)

-- Swapping two slots twice conceals both intermediate changes.
example : ∃ e : Edit Bool, e.run false ≠ false ∧ (compose e e).run false = false :=
  ⟨⟨fun _ => True, Bool.not⟩, by decide, rfl⟩

end AbiLean.Assurance
