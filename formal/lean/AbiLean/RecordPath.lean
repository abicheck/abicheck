/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordOffset

/-! The flattening proof works for every finite tree. Word positions
are counted from the beginning of the visible object, never from the
beginning of the file or of the list of declarations. -/
namespace AbiLean.RecordOffset
open SourceProjection (Env Value lookup follow Binds)
open HeaderRaw (Select)

variable {e : Env} {f : String} {v : Value} {path : List String} {n : Int} {j : Nat}

theorem located (e : Env) (f : String) :
    (locate e f).map Prod.snd = (lookup e f).map Prod.snd := by
  induction e with
  | nil => rfl
  | cons head rest ih =>
    obtain ⟨name,v⟩ := head
    by_cases eq : name = f
    · simp [locate,lookup,List.find?,eq]
    · have neq : (name == f) = false := by simp [eq]
      simpa [locate,lookup,List.find?,eq,neq,Function.comp_def] using ih

theorem segment (hit : locate e f = some (j,v)) :
    ∃ pre post, fields e = pre ++ words v ++ post ∧ pre.length = j := by
  induction e generalizing j with
  | nil => contradiction
  | cons head rest ih =>
    obtain ⟨name,w⟩ := head
    rw [locate] at hit
    split at hit
    · cases hit
      exact ⟨[],fields rest,by simp [fields],rfl⟩
    · obtain ⟨⟨i,u⟩,found,eq⟩ := Option.map_eq_some'.mp hit
      cases eq
      obtain ⟨pre,post,h,rfl⟩ := ih found
      exact ⟨words w ++ pre,post,by simp [fields,h],List.length_append _ _⟩

theorem in_member {k : Nat} (hit : locate e f = some (j,v))
    (leaf : (words v)[k]? = some n) : (fields e)[j+k]? = some n := by
  obtain ⟨pre,post,h,rfl⟩ := segment hit
  obtain ⟨lt,_⟩ := List.getElem?_eq_some_iff.mp leaf
  rw [h,List.getElem?_append_left (by rw [List.length_append]; omega),
    List.getElem?_append_right (by omega),Nat.add_sub_cancel_left,leaf]

theorem indexed (hit : index v path = some j) :
    ∃ n, follow v path = some n ∧ (words v)[j]? = some n := by
  induction path generalizing v j with
  | nil =>
    cases v with
    | integer n => cases hit; exact ⟨n,rfl,rfl⟩
    | record => contradiction
  | cons f fs ih =>
    cases v with
    | integer => contradiction
    | record e =>
      simp only [index,bind,Option.bind_eq_some,pure,Option.some.injEq] at hit
      obtain ⟨⟨i,w⟩,pos,k,later,rfl⟩ := hit
      obtain ⟨n,selected,leaf⟩ := ih later
      refine ⟨n,?_,in_member pos leaf⟩
      have same := located e f
      rw [pos] at same
      rw [follow]
      cases h : lookup e f with
      | none => simp [h] at same
      | some d =>
        have eq : w = d.2 := by simpa [h] using same
        change follow d.2 fs = some n
        rwa [← eq]

theorem exists_index (h : Select v path n) : ∃ k, index v path = some k := by
  induction h with
  | integer => exact ⟨0,rfl⟩
  | @field e f fs d n first _ ih =>
    obtain ⟨k,rest⟩ := ih
    have same := located e f
    rw [(SourceProjection.lookup_some ..).mpr first] at same
    obtain ⟨⟨i,w⟩,pos,eq⟩ := Option.map_eq_some'.mp same
    change w = d.2 at eq
    subst w
    exact ⟨i+k,by simp [index,pos,rest]⟩

theorem selected_iff :
    Select v path n ↔ ∃ k, index v path = some k ∧ (words v)[k]? = some n := by
  constructor
  · intro h
    obtain ⟨k,pos⟩ := exists_index h
    obtain ⟨m,sel,leaf⟩ := indexed pos
    rw [HeaderRaw.select_iff.mp h] at sel
    cases sel
    exact ⟨_,pos,leaf⟩
  · rintro ⟨k,pos,leaf⟩
    obtain ⟨m,sel,eq⟩ := indexed pos
    rw [leaf] at eq
    cases eq
    exact HeaderRaw.select_iff.mpr sel

end AbiLean.RecordOffset
