/- SPDX-License-Identifier: Apache-2.0 -/
import Init

/-!
# Aligning successful protection operations to diagnostic bytes

The input is one ordered stream of successful operations. A write
contributes the count actually returned for stderr. A protection
operation contributes its address and length. Capture, filtering and
the association of stderr bytes with this stream are external.

There is no one-write-per-line assumption. Each protection call must
occur at a line boundary and all diagnostic bytes must be accounted for.
-/
namespace AbiLean.SealOffsets

abbrev Op := Sum Nat (Nat × Nat)
abbrev Mark := Nat × Nat × Nat

def Boundary (raw : Array UInt8) (p : Nat) : Prop :=
  p ≤ raw.size ∧ (p = 0 ∨ raw[p-1]? = some 10)

instance (raw p) : Decidable (Boundary raw p) := by unfold Boundary; infer_instance

def count : List Op → Nat
  | [] => 0
  | .inl n :: tail => n + count tail
  | .inr _ :: tail => count tail

def protections (ops : List Op) : List (Nat × Nat) :=
  ops.filterMap fun op => match op with
    | .inl _ => none
    | .inr req => some req

/-- Independent prefix specification. Index by the number of earlier
protection calls, so repeated identical calls remain distinguishable. -/
structure Aligned (raw : Array UInt8) (ops : List Op) (marks : List Mark) : Prop where
  writes : ∀ n, .inl n ∈ ops → 0 < n
  total : count ops = raw.size
  finish : Boundary raw raw.size
  lines : ∀ m ∈ marks, Boundary raw m.1
  calls : marks.map Prod.snd = protections ops
  offset : ∀ front back req, ops = front ++ .inr req :: back →
    marks[(protections front).length]? = some (count front,req)

private def positive : Op → Bool
  | .inl n => decide (0 < n)
  | .inr _ => true

private def scan (p : Nat) : List Op → List Mark
  | [] => []
  | .inl n :: tail => scan (p+n) tail
  | .inr req :: tail => (p,req) :: scan p tail

def align (raw : Array UInt8) (ops : List Op) : Option (List Mark) :=
  let marks := scan 0 ops
  if ops.all positive = true ∧ count ops = raw.size ∧ Boundary raw raw.size ∧
      marks.all (fun m => decide (Boundary raw m.1)) = true then
    some marks
  else none

variable {raw : Array UInt8} {ops : List Op} {marks : List Mark} {p j a n : Nat}

theorem count_append (xs ys : List Op) : count (xs ++ ys) = count xs + count ys := by
  induction xs with
  | nil => simp [count]
  | cons op xs ih => cases op <;> simp [count,ih,Nat.add_assoc]

private theorem scan_append (p : Nat) (xs ys : List Op) :
    scan p (xs ++ ys) = scan p xs ++ scan (p + count xs) ys := by
  induction xs generalizing p with
  | nil => simp [count,scan]
  | cons op xs ih => cases op <;> simp [count,scan,ih,Nat.add_assoc]

private theorem projected (p : Nat) (ops : List Op) :
    (scan p ops).map Prod.snd = protections ops := by
  induction ops generalizing p with
  | nil => rfl
  | cons op ops ih => cases op <;> simp [scan,ih,protections]

private theorem entry (p : Nat) (front back : List Op) (req : Nat × Nat) :
    (scan p (front ++ .inr req :: back))[(protections front).length]? =
      some (p + count front,req) := by
  rw [scan_append,← projected p front,List.length_map,
    List.getElem?_append_right (Nat.le_refl _),Nat.sub_self]
  simp [scan]

private theorem origin {m : Mark} (hit : (scan p ops)[j]? = some m) :
    ∃ front back req, ops = front ++ .inr req :: back ∧
      j = (protections front).length ∧ m = (p + count front,req) := by
  induction ops generalizing p j with
  | nil => simp [scan] at hit
  | cons op ops ih =>
    cases op with
    | inl n =>
      obtain ⟨xs,ys,r,hidx,eq,e⟩ := ih (p := p+n) hit
      exact ⟨.inl n :: xs,ys,r,by simp [hidx],eq,by simpa [count,Nat.add_assoc] using e⟩
    | inr r =>
      rw [scan] at hit
      cases j with
      | zero =>
        refine ⟨[],ops,r,rfl,rfl,?_⟩
        simp at hit
        exact hit.symm
      | succ j =>
        simp at hit
        obtain ⟨xs,ys,x,hidx,eq,e⟩ := ih (p := p) (j := j) hit
        exact ⟨.inr r :: xs,ys,x,by simp [hidx],by simp [protections] at eq ⊢; exact eq,e⟩

private theorem writes_iff :
    ops.all positive = true ↔ ∀ n, .inl n ∈ ops → 0 < n := by
  rw [List.all_eq_true]
  constructor
  · exact fun h n mem => of_decide_eq_true (h (.inl n) mem)
  · intro ok op mem
    cases op with
    | inl n => exact decide_eq_true (ok n mem)
    | inr _ => rfl

private theorem determined (h : Aligned raw ops marks) : scan 0 ops = marks := by
  have size := congrArg List.length ((projected 0 ops).trans h.calls.symm)
  simp only [List.length_map] at size
  apply List.ext_getElem?
  intro idx
  cases hit : (scan 0 ops)[idx]? with
  | none => exact (List.getElem?_eq_none (size ▸ List.getElem?_eq_none_iff.mp hit)).symm
  | some m =>
    obtain ⟨xs,ys,r,split,rfl,rfl⟩ := origin hit
    rw [Nat.zero_add]
    exact (h.offset xs ys r split).symm

theorem align_iff : align raw ops = some marks ↔ Aligned raw ops marks := by
  constructor
  · intro ok
    obtain ⟨⟨writes,total,finish,lines⟩,eq⟩ := Option.ite_none_right_eq_some.mp ok
    cases Option.some.inj eq
    refine ⟨writes_iff.mp writes,total,finish,?_,projected _ _,?_⟩
    · exact fun m mem => of_decide_eq_true (List.all_eq_true.mp lines m mem)
    · rintro xs ys req rfl
      simpa using entry 0 xs ys req
  · intro h
    refine Option.ite_none_right_eq_some.mpr ⟨⟨writes_iff.mpr h.writes,h.total,h.finish,?_⟩,
      congrArg some (determined h)⟩
    rw [determined h,List.all_eq_true]
    exact fun m mem => decide_eq_true (h.lines m mem)

theorem Aligned.index_iff (h : Aligned raw ops marks) :
    marks[j]? = some (p,a,n) ↔ ∃ front back, ops = front ++ .inr (a,n) :: back ∧
      j = (protections front).length ∧ p = count front := by
  constructor
  · intro hit
    rw [← determined h] at hit
    obtain ⟨xs,ys,r,split,idx,eq⟩ := origin hit
    rw [Nat.zero_add] at eq
    obtain ⟨rfl,rfl⟩ := Prod.mk.inj eq
    exact ⟨xs,ys,split,idx,rfl⟩
  · rintro ⟨xs,ys,split,rfl,rfl⟩
    exact h.offset xs ys _ split

theorem Aligned.mark_iff (h : Aligned raw ops marks) :
    (p,a,n) ∈ marks ↔ ∃ front back, ops = front ++ .inr (a,n) :: back ∧ p = count front := by
  rw [List.mem_iff_getElem?]
  constructor
  · rintro ⟨_,hit⟩
    obtain ⟨xs,ys,split,_,eq⟩ := h.index_iff.mp hit
    exact ⟨xs,ys,split,eq⟩
  · rintro ⟨xs,ys,split,rfl⟩
    exact ⟨_,h.offset xs ys _ split⟩

/-- Successive calls with no intervening stderr output share the same
byte offset. Their order still agrees with the order of the input tape. -/
theorem Aligned.ordered (h : Aligned raw ops marks) :
    marks.Pairwise (fun m n => m.1 ≤ n.1) := by
  have sorted (xs : List Op) (k : Nat) : (scan k xs).Pairwise (fun m n => m.1 ≤ n.1) := by
    induction xs generalizing k with
    | nil => simp [scan]
    | cons op xs ih =>
      cases op with
      | inl n => exact ih (k+n)
      | inr req =>
        rw [scan,List.pairwise_cons]
        refine ⟨?_,ih k⟩
        intro m mem
        obtain ⟨_,hit⟩ := List.mem_iff_getElem?.mp mem
        obtain ⟨_,_,_,_,_,rfl⟩ := origin hit
        exact Nat.le_add_right _ _
  rw [← determined h]
  exact sorted ops 0

/-- Fragmenting one successful write without inserting a protection
call does not change acceptance or the full sequence of marks. -/
theorem split_write (raw : Array UInt8) (front back : List Op)
    {x y : Nat} (hx : 0 < x) (hy : 0 < y) :
    align raw (front ++ .inl (x+y) :: back) =
      align raw (front ++ .inl x :: .inl y :: back) := by
  have pos : 0 < x+y := by omega
  have eq : (front ++ .inl (x+y) :: back).all positive =
      (front ++ .inl x :: .inl y :: back).all positive := by simp [positive,hx,hy,pos]
  unfold align
  simp only [eq,scan_append,count_append,scan,count,Nat.add_assoc]

end AbiLean.SealOffsets
