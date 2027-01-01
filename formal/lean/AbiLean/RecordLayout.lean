/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordTypes
import AbiLean.RecordOffset

/-!
# From declarations to initialized word layouts

The width and all int offsets, including the absence of an offset at
an invalid path, are fixed by the declaration list and the object type.
These statements concern this all-int record fragment, prior to placement.
-/
namespace AbiLean.RecordLayout
open HeaderSyntax HeaderElab RecordOffset
open SourceProjection (Value Env)

variable {ds : List Record} {ty : Ty} {x y : Init} {v w : Value} {e : Env}
  {fs : List Field} {xs : List Init} {name : String} {path : List String} {i j : Nat}

theorem width (val : Initializes ds ty x v) : Width ds ty (words v).length := by
  refine Initializes.rec (motive_1 := fun t _ v _ => Width ds t (words v).length)
    (motive_2 := fun fs _ e _ => Span ds fs (fields e).length) ?_ ?_ ?_ ?_ val
  · intro _ _
    exact .scalar
  · intro _ _ _ declared _ pieces
    exact .record declared rfl pieces
  · exact .nil
  · intro _ _ _ _ _ _ _ _ _ h t
    rw [fields,List.length_append]
    exact .cons h t

theorem span (members : Members ds fs xs e) : Span ds fs (fields e).length := by
  induction fs generalizing xs e with
  | nil => cases members; exact .nil
  | cons f fs ih =>
    cases members with
    | cons first rest =>
      rw [fields,List.length_append]
      exact .cons (width first) (ih rest)

theorem Slot.located (slot : Slot ds fs name ty i) (defs : Definitions ds)
    (members : Members ds fs xs e) :
    ∃ x v, locate e name = some (i,v) ∧ Initializes ds ty x v := by
  induction slot generalizing xs e with
  | first =>
    cases members with
    | cons first _ => exact ⟨_,_,by simp [locate],first⟩
  | later skip w _ ih =>
    cases members with
    | cons first rest =>
      obtain ⟨x,v,hit,val⟩ := ih rest
      exact ⟨x,v,by simp [locate,skip,hit,w.unique defs (width first)],val⟩

theorem slot_of_locate (members : Members ds fs xs e) (hit : locate e name = some (i,v)) :
    ∃ ty x, Slot ds fs name ty i ∧ Initializes ds ty x v := by
  induction fs generalizing xs e i with
  | nil => cases members; contradiction
  | cons f fs ih =>
    cases members with
    | @cons t label _ _ _ _ _ first rest =>
      rw [locate] at hit
      split at hit
      · rename_i eq
        subst label
        cases hit
        exact ⟨_,_,.first,first⟩
      · rename_i other
        obtain ⟨⟨k,z⟩,found,eq⟩ := Option.map_eq_some'.mp hit
        cases eq
        obtain ⟨ty,x,slot,val⟩ := ih rest found
        exact ⟨ty,x,.later other (width first) slot,val⟩

theorem offset_iff (defs : Definitions ds) (val : Initializes ds ty x v) :
    Offset ds ty path j ↔ index v path = some j := by
  induction path generalizing ty x v j with
  | nil =>
    cases val with
    | scalar =>
      constructor
      · intro off; cases off; rfl
      · intro eq; cases eq; exact .scalar
    | record =>
      constructor
      · intro off; cases off
      · intro impossible; contradiction
  | cons name path ih =>
    cases val with
    | scalar =>
      constructor
      · intro off; cases off
      · intro impossible; contradiction
    | record dec members =>
      constructor
      · intro off
        cases off with
        | record other eq slot sub =>
          cases same_tag defs other dec eq
          obtain ⟨_,_,hit,typed⟩ := slot.located defs members
          simp [index,hit,(ih typed).mp sub]
      · intro ok
        rw [index] at ok
        obtain ⟨⟨i,z⟩,hit,later⟩ := Option.bind_eq_some.mp ok
        obtain ⟨k,sub,eq⟩ := Option.bind_eq_some.mp later
        cases eq
        obtain ⟨t,y,slot,typed⟩ := slot_of_locate members hit
        exact .record dec rfl slot ((ih typed).mpr sub)

theorem contained (defs : Definitions ds) (val : Initializes ds ty x v)
    (hit : index v path = some j) : j < (words v).length :=
  ((offset_iff defs val).mpr hit).bound defs (width val)

theorem independent (defs : Definitions ds) (a : Initializes ds ty x v)
    (b : Initializes ds ty y w) :
    (words v).length = (words w).length ∧ ∀ path, index v path = index w path := by
  refine ⟨(width a).unique defs (width b),?_⟩
  intro path
  cases av : index v path with
  | some j => exact ((offset_iff defs b).mp ((offset_iff defs a).mpr av)).symm
  | none =>
    cases bw : index w path with
    | none => rfl
    | some j =>
      have := (offset_iff defs a).mp ((offset_iff defs b).mpr bw)
      rw [av] at this
      contradiction

end AbiLean.RecordLayout
