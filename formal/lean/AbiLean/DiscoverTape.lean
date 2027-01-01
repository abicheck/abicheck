/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealOffsets

/-!
# Positions of file operations in an interleaved diagnostic stream

One tape contains literal stderr fragments, the other contains write counts
and protection calls. At each file operation compare both its position and
its occurrence index. A cache mmap is represented by none.
-/
namespace AbiLean.DiscoverTape

abbrev Effect := Option String
abbrev Tape (α : Type) := List (Sum α Effect)
abbrev Marks := List (Nat × Effect)
abbrev Plan := Tape (List UInt8)
abbrev Trace := Tape SealOffsets.Op

def output (p : Plan) : List UInt8 := (p.filterMap Sum.getLeft?).flatten

def ops (t : Trace) : List SealOffsets.Op := t.filterMap Sum.getLeft?

def effects {α} (t : Tape α) := t.filterMap Sum.getRight?

def amount : SealOffsets.Op → Nat
  | .inl n => n
  | .inr _ => 0

variable {α : Type}

def count (f : α → Nat) (t : Tape α) := ((t.filterMap Sum.getLeft?).map f).sum

def stamp (f : α → Nat) (pos : Nat) : Tape α → Marks
  | [] => []
  | .inl a :: xs => stamp f (pos + f a) xs
  | .inr e :: xs => (pos,e) :: stamp f pos xs

def indexed (p : Plan) := stamp List.length 0 p

def recorded (t : Trace) := stamp amount 0 t

theorem append (f : α → Nat) (p : Nat) (xs ys : Tape α) :
    stamp f p (xs ++ ys) = stamp f p xs ++ stamp f (p + count f xs) ys := by
  induction xs generalizing p with
  | nil => simp [count,stamp]
  | cons x xs ih =>
    cases x <;> simp [count,stamp,ih,Nat.add_assoc,Sum.getLeft?]

theorem order (f : α → Nat) (p : Nat) (t : Tape α) :
    (stamp f p t).map Prod.snd = effects t := by
  induction t generalizing p with
  | nil => rfl
  | cons x xs ih => cases x <;> simp [effects,stamp,ih,Sum.getRight?]

theorem position (f : α → Nat) (xs ys : Tape α) (e : Effect) :
    (stamp f 0 (xs ++ .inr e :: ys))[(effects xs).length]? = some (count f xs,e) := by
  have len := congrArg List.length (order f 0 xs)
  rw [List.length_map] at len
  rw [append,List.getElem?_append_right (by omega),len,Nat.sub_self,Nat.zero_add]
  simp [stamp]

theorem bytes (p : Plan) : count List.length p = (output p).length := by
  simp [count,output,List.length_flatten]

theorem writes (t : Trace) : count amount t = SealOffsets.count (ops t) := by
  induction t with
  | nil => rfl
  | cons x xs ih =>
    cases x with
    | inr => exact ih
    | inl a => cases a <;> simp [count,ops,amount,SealOffsets.count,Sum.getLeft?] at * <;> exact ih

/-- There is no fixed grouping into writev calls. Agreement requires the
two ordered lists of file operations and the stderr lengths at every cut. -/
structure Matches (t : Trace) (p : Plan) : Prop where
  all : effects t = effects p
  cuts : ∀ a b e, t = a ++ .inr e :: b →
    (indexed p)[(effects a).length]? = some (SealOffsets.count (ops a),e)

private theorem locate {xs : Tape α} {i : Nat} (h : i < (effects xs).length) :
    ∃ a b e, xs = a ++ .inr e :: b ∧ (effects a).length = i := by
  induction xs generalizing i with
  | nil => simp [effects] at h
  | cons x xs ih =>
    cases x with
    | inl x =>
      obtain ⟨a,b,e,rfl,eq⟩ := ih h
      exact ⟨.inl x :: a,b,e,rfl,eq⟩
    | inr x =>
      cases i with
      | zero => exact ⟨[],xs,x,rfl,rfl⟩
      | succ j =>
        obtain ⟨a,b,e,rfl,eq⟩ := ih (Nat.lt_of_succ_lt_succ h)
        exact ⟨.inr x :: a,b,e,rfl,congrArg Nat.succ eq⟩

theorem matches_iff {t : Trace} {p : Plan} : recorded t = indexed p ↔ Matches t p := by
  constructor
  · intro eq
    refine ⟨(order amount 0 t).symm.trans
      ((congrArg (List.map Prod.snd) eq).trans (order List.length 0 p)),?_⟩
    rintro a b e rfl
    rw [← eq,recorded,position,writes]
  · intro h
    have l : (recorded t).length = (effects t).length := by
      rw [← order amount 0 t,List.length_map]; rfl
    have r : (indexed p).length = (effects t).length := by
      rw [h.all,← order List.length 0 p,List.length_map]; rfl
    apply List.ext_getElem?
    intro i
    by_cases lt : i < (effects t).length
    · obtain ⟨a,b,e,rfl,rfl⟩ := locate lt
      rw [h.cuts _ _ _ rfl,recorded,position,writes]
    · rw [List.getElem?_eq_none (by omega),List.getElem?_eq_none (by omega)]

/-- Each operation in the expected list has a concrete witness in the trace. -/
theorem witness {t : Trace} {a b : Plan} {e : Effect}
    (h : Matches t (a ++ .inr e :: b)) :
    ∃ x y, t = x ++ .inr e :: y ∧ (effects x).length = (effects a).length ∧
      SealOffsets.count (ops x) = (output a).length := by
  have lt : (effects a).length < (effects t).length := by
    rw [h.all]
    simp [effects,List.filterMap_append,Sum.getRight?]
  obtain ⟨x,y,c,eq,len⟩ := locate lt
  have pos := h.cuts _ _ _ eq
  rw [len,indexed,position,bytes] at pos
  obtain ⟨eqn,rfl⟩ := Prod.mk.inj (Option.some.inj pos)
  exact ⟨_,_,eq,len,eqn.symm⟩

end AbiLean.DiscoverTape
