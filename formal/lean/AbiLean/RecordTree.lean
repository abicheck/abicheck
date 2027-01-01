/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordPath
import AbiLean.RecordLayout
import AbiLean.RecordBytes

/-!
# Arbitrary initialized contents at a fixed type

A record of w leaves admits every w-tuple of supported integers by
changing only the positional initializer. No claim about a compiler
having emitted all these byte patterns is required.
-/
namespace AbiLean.RecordTree
open HeaderSyntax HeaderElab RecordOffset
open SourceProjection (Value Env Binds)

def Valid (xs : List Int) := ∀ n ∈ xs, RecordBytes.Fits n

variable {ds : List Record} {t : Ty} {z : Init} {v : Value} {e : Env} {d : String × Value}
  {h : Header} {f : String} {xs ys : List Int}

theorem valid (val : Initializes ds t z v) : Valid (words v) := by
  refine Initializes.rec (motive_1 := fun _ _ v _ => Valid (words v))
    (motive_2 := fun _ _ e _ => Valid (fields e)) ?_ ?_ ?_ ?_ val
  · intro n fit x mem
    simp [words] at mem
    rw [mem]
    unfold RecordBytes.Fits
    omega
  · intro _ _ _ _ _ ih; exact ih
  · exact fun _ h => nomatch h
  · intro _ _ _ _ _ _ _ _ _ first rest n hit
    rcases List.mem_append.mp hit with a | b
    · exact first n a
    · exact rest n b

theorem split (ok : Valid xs) (k : Nat) : Valid (xs.take k) ∧ Valid (xs.drop k) :=
  ⟨fun n h => ok n (List.mem_of_mem_take h),fun n h => ok n (List.mem_of_mem_drop h)⟩

theorem realize (val : Initializes ds t z v) :
    ∀ data, Valid data → data.length = (words v).length →
      ∃ y w, Initializes ds t y w ∧ words w = data := by
  refine Initializes.rec
    (motive_1 := fun t _ v _ => ∀ data, Valid data → data.length = (words v).length →
      ∃ y w, Initializes ds t y w ∧ words w = data)
    (motive_2 := fun fs _ e _ => ∀ data, Valid data → data.length = (fields e).length →
      ∃ ys env, Members ds fs ys env ∧ fields env = data) ?_ ?_ ?_ ?_ val
  · intro n _ data ok len
    match data with
    | [] => contradiction
    | [x] =>
      have fit := ok x (by simp)
      unfold RecordBytes.Fits at fit
      refine ⟨_,_,.scalar (n := x.toNat) (by omega),?_⟩
      simp [words,Int.toNat_of_nonneg fit.1]
    | x :: y :: zs => simp [words] at len
  · intro d _ _ dec _ ih data ok len
    obtain ⟨ys,env,init,eq⟩ := ih data ok len
    exact ⟨_,_,.record dec init,eq⟩
  · intro data _ len
    cases data with
    | nil => exact ⟨_,_,.nil,rfl⟩
    | cons => contradiction
  · intro t name fs _ _ v env _ _ a b data ok len
    rw [fields,List.length_append] at len
    obtain ⟨left,right⟩ := split ok (words v).length
    obtain ⟨_,_,first,front⟩ := a _ left (by rw [List.length_take]; omega)
    obtain ⟨_,_,rest,back⟩ := b _ right (by rw [List.length_drop]; omega)
    exact ⟨_,_,.cons first rest,by rw [fields,front,back,List.take_append_drop]⟩

theorem contextual (defs : Definitions ds) (val : Initializes ds t z v) :
    (∃ y w, Initializes ds t y w ∧ words w = xs ∧ ∀ p, index w p = index v p) ↔
      Valid xs ∧ xs.length = (words v).length := by
  constructor
  · rintro ⟨y,w,init,rfl,_⟩
    exact ⟨valid init,(RecordLayout.independent defs init val).1⟩
  · rintro ⟨ok,len⟩
    obtain ⟨y,w,init,eq⟩ := realize val xs ok len
    exact ⟨y,w,init,eq,(RecordLayout.independent defs init val).2⟩

/-- Match a visible binding to the actual declaration, including
the type and initializer of the shadowing object when present. -/
def declaration (h : Header) (name : String) : Option Obj :=
  ((h.localObj.toList ++ h.globalObj.toList).find? fun o => o.name == name)

theorem typed (ok : Elaborates h e) (hit : Binds e f d) :
    ∃ o, declaration h f = some o ∧ Initializes h.defs o.ty o.init d.2 := by
  have lk := (SourceProjection.lookup_some ..).mpr hit
  obtain ⟨_,a,b,left,right,rfl⟩ := ok
  unfold declaration
  cases L : h.localObj with
  | some l =>
    rw [L] at right
    cases right with
    | object val =>
      by_cases eq : l.name = f
      · simp [SourceProjection.lookup,eq] at lk
        subst d
        exact ⟨l,by simp [eq],val⟩
      · have no : (l.name == f) = false := by simp [eq]
        cases G : h.globalObj with
        | none =>
          rw [G] at left
          cases left
          simp [SourceProjection.lookup,List.find?,no] at lk
        | some g =>
          rw [G] at left
          cases left with
          | object x =>
            simp [SourceProjection.lookup,List.find?,no] at lk
            split at lk <;> simp_all <;> subst d <;> exact x
  | none =>
    rw [L] at right
    cases right
    cases G : h.globalObj with
    | none =>
      rw [G] at left
      cases left
      contradiction
    | some g =>
      rw [G] at left
      cases left with
      | object x =>
        simp [SourceProjection.lookup,List.find?] at lk
        split at lk <;> simp_all <;> subst d <;> exact x

end AbiLean.RecordTree
