/-
Which launches of a SYCL kernel a new library still accepts.

A kernel can require device aspects, one work-group size and one sub-group size
(SYCL 2020 5.8.1). The runtime rejects a launch that does not meet them. A
client breaks when a launch the old kernel accepted is rejected by the new one.
-/

namespace AbiLean.SyclLaunch

/-- What one kernel requires. `Range` is a local range with its rank. -/
structure Requirements (Aspect Range SubGroup : Type) where
  aspect : Aspect → Bool
  workGroup : Option Range
  subGroup : Option SubGroup

/-- A device and the local range a client submits with. -/
structure Launch (Aspect Range SubGroup : Type) where
  has : Aspect → Bool
  localRange : Range
  supports : SubGroup → Bool

variable {Aspect Range SubGroup : Type}

def Accepts (kernel : Requirements Aspect Range SubGroup)
    (launch : Launch Aspect Range SubGroup) : Prop :=
  (∀ a, kernel.aspect a = true → launch.has a = true) ∧
  (∀ r, kernel.workGroup = some r → launch.localRange = r) ∧
  (∀ s, kernel.subGroup = some s → launch.supports s = true)

/-- Some launch works with the old library and is rejected by the new one. -/
def Breaks (old new : Requirements Aspect Range SubGroup) : Prop :=
  ∃ launch, Accepts old launch ∧ ¬ Accepts new launch

def AspectAdded (old new : Requirements Aspect Range SubGroup) : Prop :=
  ∃ a, new.aspect a = true ∧ old.aspect a = false

def WorkGroupFixed (old new : Requirements Aspect Range SubGroup) : Prop :=
  ∃ r, new.workGroup = some r ∧ old.workGroup ≠ some r

def SubGroupFixed (old new : Requirements Aspect Range SubGroup) : Prop :=
  ∃ s, new.subGroup = some s ∧ old.subGroup ≠ some s

/-- A client breaks exactly when an aspect is added, or a size is required that
the old kernel did not require. Nothing else about the requirements matters. -/
theorem breaks_iff [DecidableEq SubGroup] [Inhabited Range]
    (other : ∀ r : Range, ∃ r', r' ≠ r)
    (old new : Requirements Aspect Range SubGroup) :
    Breaks old new ↔
      AspectAdded old new ∨ WorkGroupFixed old new ∨ SubGroupFixed old new := by
  constructor
  · rintro ⟨launch, ⟨aspects, group, sub⟩, rejected⟩
    refine Classical.byContradiction fun none => rejected ⟨?_, ?_, ?_⟩
    · intro a required
      refine aspects a (Classical.byContradiction fun absent => none (.inl ⟨a, required, ?_⟩))
      simpa using absent
    · intro r required
      exact group r (Classical.byContradiction fun absent =>
        none (.inr (.inl ⟨r, required, absent⟩)))
    · intro s required
      exact sub s (Classical.byContradiction fun absent =>
        none (.inr (.inr ⟨s, required, absent⟩)))
  · rintro (⟨a, required, absent⟩ | ⟨r, required, absent⟩ | ⟨s, required, absent⟩)
    · refine ⟨⟨old.aspect, old.workGroup.getD default, fun _ => true⟩,
        ⟨fun _ h => h, fun r h => by simp [h], fun _ _ => rfl⟩, fun accepted => ?_⟩
      have := accepted.1 a required
      simp [absent] at this
    · obtain ⟨r', different⟩ := other r
      refine ⟨⟨fun _ => true, old.workGroup.getD r', fun _ => true⟩,
        ⟨fun _ _ => rfl, fun _ h => by simp [h], fun _ _ => rfl⟩, fun accepted => ?_⟩
      have equal := accepted.2.1 r required
      cases before : old.workGroup with
      | none => simp [before] at equal; exact different equal
      | some b => simp [before] at equal; exact absent (by rw [before, equal])
    · refine ⟨⟨fun _ => true, old.workGroup.getD default, fun t => decide (old.subGroup = some t)⟩,
        ⟨fun _ _ => rfl, fun _ h => by simp [h], fun t h => by simp [h]⟩, fun accepted => ?_⟩
      have := accepted.2.2 s required
      simp [absent] at this

/-- Dropping requirements is safe. -/
theorem relaxing_safe [DecidableEq SubGroup] [Inhabited Range]
    (other : ∀ r : Range, ∃ r', r' ≠ r)
    (old new : Requirements Aspect Range SubGroup)
    (aspects : ∀ a, new.aspect a = true → old.aspect a = true)
    (group : new.workGroup = none ∨ new.workGroup = old.workGroup)
    (sub : new.subGroup = none ∨ new.subGroup = old.subGroup) :
    ¬ Breaks old new := by
  rw [breaks_iff other]
  rintro (⟨a, required, absent⟩ | ⟨r, required, absent⟩ | ⟨s, required, absent⟩)
  · simp [aspects a required] at absent
  · rcases group with h | h
    · simp [h] at required
    · exact absent (h ▸ required)
  · rcases sub with h | h
    · simp [h] at required
    · exact absent (h ▸ required)

/-! ## The enumerated space -/

/-- Two aspects, four local ranges and two sub-group sizes. `[8]` and `[8, 1]`
have equal extents and different ranks. -/
structure Case where
  aspects : List String
  workGroup : Option (List Nat)
  subGroup : Option Nat
  deriving DecidableEq, Repr

def cases : List Case :=
  [[], ["fp16"], ["fp64"], ["fp16", "fp64"]].flatMap fun aspects =>
    [none, some [8], some [16], some [8, 1], some [1, 8]].flatMap fun workGroup =>
      [none, some 8, some 16].map fun subGroup => ⟨aspects, workGroup, subGroup⟩

def Case.requirements (case : Case) : Requirements String (List Nat) Nat :=
  ⟨fun a => case.aspects.contains a, case.workGroup, case.subGroup⟩

def aspectAdded (old new : Case) : Bool :=
  new.aspects.any fun a => !old.aspects.contains a

def sizeFixed (old new : Case) : Bool :=
  (new.workGroup.isSome && new.workGroup != old.workGroup) ||
  (new.subGroup.isSome && new.subGroup != old.subGroup)

/-- The two exported bits say exactly when an old launch is rejected. -/
theorem bits_decide_break (old new : Case) :
    (aspectAdded old new || sizeFixed old new) = true ↔
      Breaks old.requirements new.requirements := by
  have other : ∀ r : List Nat, ∃ r', r' ≠ r := fun r => ⟨0 :: r, by
    intro h; have := congrArg List.length h; simp at this⟩
  rw [breaks_iff other]
  simp only [aspectAdded, sizeFixed, AspectAdded, WorkGroupFixed, SubGroupFixed,
    Case.requirements, Bool.or_eq_true, Bool.and_eq_true, List.any_eq_true,
    Bool.not_eq_true', bne_iff_ne, Option.isSome_iff_exists]
  constructor
  · rintro (⟨a, member, absent⟩ | ⟨⟨r, required⟩, differs⟩ | ⟨⟨s, required⟩, differs⟩)
    · exact .inl ⟨a, by simpa using member, absent⟩
    · exact .inr (.inl ⟨r, required, fun h => differs (required.trans h.symm)⟩)
    · exact .inr (.inr ⟨s, required, fun h => differs (required.trans h.symm)⟩)
  · rintro (⟨a, member, absent⟩ | ⟨r, required, differs⟩ | ⟨s, required, differs⟩)
    · exact .inl ⟨a, by simpa using member, absent⟩
    · exact .inr (.inl ⟨⟨r, required⟩, fun h => differs (h ▸ required)⟩)
    · exact .inr (.inr ⟨⟨s, required⟩, fun h => differs (h ▸ required)⟩)

theorem case_count : cases.length = 60 := by decide

theorem cases_distinct : cases.Nodup := by decide

end AbiLean.SyclLaunch
