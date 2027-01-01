/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderElab

/-!
# Declared widths and field offsets in the all-int fragment

Each ordinary int has width and alignment one word. A field occupies its
full width before the next field starts. A path selects a word only when
it ends at an int. None of the judgments uses an initializer or value.
-/
namespace AbiLean.RecordLayout
open HeaderSyntax HeaderElab

mutual
  inductive Width (ds : List Record) : Ty → Nat → Prop where
    | scalar : Width ds .scalar 1
    | record {d name n} (declared : d ∈ ds) (hit : d.name = name)
        (parts : Span ds d.fields n) : Width ds (.tag name) n

  inductive Span (ds : List Record) : List Field → Nat → Prop where
    | nil : Span ds [] 0
    | cons {ty label fs n m} (first : Width ds ty n) (rest : Span ds fs m) :
        Span ds ((ty,label) :: fs) (n + m)
end

/-- The displacement of a member includes the full widths of its predecessors. -/
inductive Slot (ds : List Record) : List Field → String → Ty → Nat → Prop where
  | first {name ty fs} : Slot ds ((ty,name) :: fs) name ty 0
  | later {name label ty t fs n i} (skip : label ≠ name)
      (first : Width ds t n) (rest : Slot ds fs name ty i) :
      Slot ds ((t,label) :: fs) name ty (n + i)

inductive Offset (ds : List Record) : Ty → List String → Nat → Prop where
  | scalar : Offset ds .scalar [] 0
  | record {d name field ty path i j} (declared : d ∈ ds) (hit : d.name = name)
      (member : Slot ds d.fields field ty i) (within : Offset ds ty path j) :
      Offset ds (.tag name) (field :: path) (i + j)

variable {ds : List Record} {ty t : Ty} {fs : List Field} {name : String}
  {path : List String} {i j n m : Nat}

theorem same_tag (defs : Definitions ds) {d g : Record}
    (a : d ∈ ds) (b : g ∈ ds) (eq : d.name = g.name) : d = g :=
  Option.some.inj (((tag_iff defs.1).mpr ⟨a,eq⟩).symm.trans
    ((tag_iff defs.1).mpr ⟨b,rfl⟩))

theorem Width.unique (a : Width ds ty n) (defs : Definitions ds) (b : Width ds ty m) :
    n = m := by
  refine Width.rec (motive_1 := fun t n _ => ∀ {k}, Width ds t k → n = k)
    (motive_2 := fun fs n _ => ∀ {k}, Span ds fs k → n = k) ?_ ?_ ?_ ?_ a b
  · intro _ w
    cases w; rfl
  · intro _ _ _ dec ha _ ih _ w
    cases w with
    | record other hb parts =>
      cases same_tag defs dec other (ha.trans hb.symm)
      exact ih parts
  · intro _ s
    cases s; rfl
  · intro _ _ _ _ _ _ _ ih rest _ s
    cases s with
    | cons h t => rw [ih h,rest t]

theorem Span.unique (a : Span ds fs n) (defs : Definitions ds) (b : Span ds fs m) :
    n = m := by
  induction fs generalizing n m with
  | nil => cases a; cases b; rfl
  | cons f rest ih =>
    cases a with
    | cons ha ta =>
      cases b with
      | cons hb tb => rw [ha.unique defs hb,ih ta tb]

theorem Slot.unique (a : Slot ds fs name ty i) (defs : Definitions ds)
    (b : Slot ds fs name t j) : ty = t ∧ i = j := by
  induction a generalizing t j with
  | first =>
    cases b with
    | first => exact ⟨rfl,rfl⟩
    | later skip => exact (skip rfl).elim
  | later skip width _ ih =>
    cases b with
    | first => exact (skip rfl).elim
    | later _ width' rest =>
      obtain ⟨typeEq,offsetEq⟩ := ih rest
      exact ⟨typeEq,by rw [width.unique defs width',offsetEq]⟩

theorem Offset.unique (a : Offset ds ty path i) (defs : Definitions ds)
    (b : Offset ds ty path j) : i = j := by
  induction a generalizing j with
  | scalar => cases b; rfl
  | record dec ha src _ ih =>
    cases b with
    | record other hb dst tail =>
      cases same_tag defs dec other (ha.trans hb.symm)
      obtain ⟨rfl,eq⟩ := src.unique defs dst
      rw [eq,ih tail]

/-- A selected member is fully contained in the declared field list. -/
theorem Slot.bound (a : Slot ds fs name ty i) (defs : Definitions ds)
    (all : Span ds fs n) : ∃ w, Width ds ty w ∧ i + w ≤ n := by
  induction a generalizing n with
  | first =>
    cases all with
    | cons w _ => exact ⟨_,w,by omega⟩
  | later _ width _ ih =>
    cases all with
    | cons w rest =>
      have := width.unique defs w
      obtain ⟨_,size,fit⟩ := ih rest
      exact ⟨_,size,by omega⟩

theorem Offset.bound (a : Offset ds ty path i) (defs : Definitions ds)
    (all : Width ds ty n) : i < n := by
  induction a generalizing n with
  | scalar => cases all; decide
  | record dec ha member _ ih =>
    cases all with
    | record other hb parts =>
      cases same_tag defs dec other (ha.trans hb.symm)
      obtain ⟨_,size,fit⟩ := member.bound defs parts
      have := ih size
      omega

end AbiLean.RecordLayout
