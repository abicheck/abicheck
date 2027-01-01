/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataMemory

/-!
# Diagnostics for reads across protection boundaries

The policy supplies a denial or permits a byte. A missing byte under
permission leaves the read unsupported. A denial needs no backing byte.
Offsets are relative to the start of the read, in increasing address order.
-/
namespace AbiLean.PageRead
open DataMemory (Memory load Contains encode encode_length)

inductive Denial where
  | unmapped
  | protectedPage
  deriving Repr, DecidableEq

abbrev Policy := Nat → Option Denial

inductive Result where
  | fault (index : Nat) (reason : Denial)
  | value (v : Nat)
  deriving Repr, DecidableEq

private def prepend (b : UInt8) : Result → Result
  | .fault k r => .fault (k+1) r
  | .value v => .value (b.toNat + 256 * v)

def read (mem : Memory) (policy : Policy) (p : Nat) : Nat → Option Result
  | 0 => some (.value 0)
  | n+1 =>
    match policy p with
    | some r => some (.fault 0 r)
    | none => do
      let b ← mem p
      return prepend b (← read mem policy (p+1) n)

def Allowed (policy : Policy) (p n : Nat) : Prop :=
  ∀ k < n, policy (p+k) = none

def First (policy : Policy) (p n k : Nat) (r : Denial) : Prop :=
  k < n ∧ Allowed policy p k ∧ policy (p+k) = some r

variable {mem mem' : Memory} {policy policy' : Policy} {p q n m k v x y : Nat}
  {r : Denial}

theorem allowed_succ : Allowed policy p (n+1) ↔ policy p = none ∧ Allowed policy (p+1) n := by
  constructor
  · intro h
    refine ⟨h 0 (Nat.succ_pos _),?_⟩
    intro i lt
    simpa [Nat.add_assoc,Nat.add_comm 1 i] using h (i+1) (Nat.succ_lt_succ lt)
  · rintro ⟨head,tail⟩ i lt
    cases i with
    | zero => exact head
    | succ i =>
      simpa [Nat.add_assoc,Nat.add_comm 1 i] using tail i (Nat.lt_of_succ_lt_succ lt)

theorem first_zero : First policy p (n+1) 0 r ↔ policy p = some r := by
  simp [First,Allowed]

theorem first_succ :
    First policy p (n+1) (k+1) r ↔ policy p = none ∧ First policy (p+1) n k r := by
  simp only [First,allowed_succ,Nat.succ_lt_succ_iff,Nat.add_assoc,Nat.add_comm 1 k]
  exact ⟨fun ⟨lt,⟨h,t⟩,last⟩ => ⟨h,lt,t,last⟩,fun ⟨h,lt,t,last⟩ => ⟨lt,⟨h,t⟩,last⟩⟩

theorem value_iff :
    read mem policy p n = some (.value v) ↔ Allowed policy p n ∧ load mem p n = some v := by
  induction n generalizing p v with
  | zero => simp [read,Allowed,load]
  | succ n ih =>
    cases h : policy p with
    | some d => simp [read,h,allowed_succ]
    | none =>
      cases b : mem p with
      | none => simp [read,h,b,allowed_succ,load]
      | some u =>
        simp only [read,h,b,allowed_succ,load,true_and,bind,Option.some_bind,
          Option.bind_eq_some,pure,Option.some.injEq]
        constructor
        · rintro ⟨out,got,eq⟩
          cases out with
          | fault => contradiction
          | value w =>
            obtain ⟨allow,rest⟩ := ih.mp got
            exact ⟨allow,w,rest,Result.value.inj eq⟩
        · rintro ⟨allow,w,rest,rfl⟩
          exact ⟨.value w,ih.mpr ⟨allow,rest⟩,rfl⟩

private theorem backed_succ :
    (∀ i < n+1, mem (p+i) ≠ none) ↔ mem p ≠ none ∧ ∀ i < n, mem (p+1+i) ≠ none := by
  constructor
  · intro h
    refine ⟨h 0 (Nat.succ_pos _),?_⟩
    intro i lt
    simpa [Nat.add_assoc,Nat.add_comm 1 i] using h (i+1) (Nat.succ_lt_succ lt)
  · rintro ⟨head,tail⟩ i lt
    cases i with
    | zero => exact head
    | succ i =>
      simpa [Nat.add_assoc,Nat.add_comm 1 i] using tail i (Nat.lt_of_succ_lt_succ lt)

/-- No data is required at or beyond the denied address. -/
theorem fault_exact :
    read mem policy p n = some (.fault k r) ↔
      First policy p n k r ∧ ∀ i < k, mem (p+i) ≠ none := by
  induction n generalizing p k with
  | zero => simp [read,First]
  | succ n ih =>
    cases k with
    | zero =>
      cases h : policy p with
      | some d => simp [read,h,first_zero]
      | none =>
        cases b : mem p <;> cases t : read mem policy (p+1) n with
        | none => simp [read,h,b,t,first_zero]
        | some out => cases out <;> simp [read,h,b,t,first_zero,prepend]
    | succ k =>
      cases h : policy p with
      | some d =>
        rw [read,h,first_succ,h]
        constructor
        · intro eq; cases eq
        · intro bad; cases bad.1.1
      | none =>
        cases b : mem p with
        | none => simp [read,h,b,first_succ,backed_succ]
        | some u =>
          simp [read,h,b,first_succ,backed_succ,bind,Option.bind_eq_some]
          rw [← ih]
          constructor
          · rintro ⟨out,got,eq⟩
            cases out with
            | value => contradiction
            | fault a d =>
              simp only [prepend,Result.fault.injEq,Nat.succ.injEq] at eq
              rw [eq.1,eq.2] at got
              exact got
          · intro got
            exact ⟨.fault k r,got,rfl⟩

theorem fault_iff (total : ∀ i < n, mem (p+i) ≠ none) :
    read mem policy p n = some (.fault k r) ↔ First policy p n k r :=
  fault_exact.trans ⟨And.left,fun first => ⟨first,fun i lt => total i (Nat.lt_trans lt first.1)⟩⟩

theorem First.unique {l : Nat} {s : Denial} (a : First policy p n k r)
    (b : First policy p n l s) : k = l ∧ r = s := by
  have h₁ : ¬ k < l := fun lt => Option.some_ne_none r (a.2.2.symm.trans (b.2.1 k lt))
  have h₂ : ¬ l < k := fun lt => Option.some_ne_none s (b.2.2.symm.trans (a.2.1 l lt))
  have eq : k = l := by omega
  subst l
  exact ⟨rfl,Option.some.inj (a.2.2.symm.trans b.2.2)⟩

/-- Unsupported reads have a missing byte in their permitted prefix. -/
theorem unsupported_iff :
    read mem policy p n = none ↔ ∃ i < n, Allowed policy p (i+1) ∧ mem (p+i) = none := by
  induction n generalizing p with
  | zero => simp [read]
  | succ n ih =>
    cases h : policy p with
    | some r => simp [read,h,allowed_succ]
    | none =>
      cases b : mem p with
      | none =>
        exact ⟨fun _ => ⟨0,Nat.succ_pos _,allowed_succ.mpr ⟨h,by simp [Allowed]⟩,b⟩,
          fun _ => by simp [read,h,b]⟩
      | some u =>
        have tail : read mem policy p (n+1) = none ↔ read mem policy (p+1) n = none := by
          cases t : read mem policy (p+1) n <;> simp [read,h,b,t]
        rw [tail,ih]
        constructor
        · rintro ⟨i,lt,allow,missing⟩
          refine ⟨i+1,Nat.succ_lt_succ lt,allowed_succ.mpr ⟨h,allow⟩,?_⟩
          simpa [Nat.add_assoc,Nat.add_comm 1 i] using missing
        · rintro ⟨i,lt,allow,missing⟩
          cases i with
          | zero => simp [b] at missing
          | succ i =>
            refine ⟨i,Nat.lt_of_succ_lt_succ lt,(allowed_succ.mp allow).2,?_⟩
            simpa [Nat.add_assoc,Nat.add_comm 1 i] using missing

theorem load_exists (total : ∀ i < n, mem (p+i) ≠ none) :
    ∃ v, load mem p n = some v := by
  induction n generalizing p with
  | zero => exact ⟨0,rfl⟩
  | succ n ih =>
    obtain ⟨h,t⟩ := backed_succ.mp total
    obtain ⟨b,head⟩ := Option.ne_none_iff_exists'.mp h
    obtain ⟨v,tail⟩ := ih t
    exact ⟨b.toNat + 256 * v,by rw [load,head,tail]; rfl⟩

theorem total (backed : ∀ i < n, mem (p+i) ≠ none) :
    ∃ result, read mem policy p n = some result := by
  induction n generalizing p with
  | zero => exact ⟨.value 0,rfl⟩
  | succ n ih =>
    cases allowed : policy p with
    | some d => exact ⟨.fault 0 d,(fault_iff backed).mpr (first_zero.mpr allowed)⟩
    | none =>
      obtain ⟨h,t⟩ := backed_succ.mp backed
      obtain ⟨b,head⟩ := Option.ne_none_iff_exists'.mp h
      obtain ⟨res,tail⟩ := ih t
      exact ⟨prepend b res,by simp [read,allowed,head,tail]⟩

theorem read_exists (backed : ∀ i < n, mem (p+i) ≠ none) :
    ∃ result, read mem policy p n = some result :=
  total backed

theorem transport (bytes : ∀ i < n, mem (p+i) = mem' (q+i))
    (policies : ∀ i < n, policy (p+i) = policy' (q+i)) :
    read mem policy p n = read mem' policy' q n := by
  induction n generalizing p q with
  | zero => rfl
  | succ n ih =>
    have head : mem p = mem' q := bytes 0 (Nat.succ_pos _)
    have perm : policy p = policy' q := policies 0 (Nat.succ_pos _)
    have tail : read mem policy (p+1) n = read mem' policy' (q+1) n := by
      apply ih
      · intro i lt
        simpa [Nat.add_assoc,Nat.add_comm 1 i] using bytes (i+1) (Nat.succ_lt_succ lt)
      · intro i lt
        simpa [Nat.add_assoc,Nat.add_comm 1 i] using policies (i+1) (Nat.succ_lt_succ lt)
    rw [read,read,head,perm,tail]

/-- A successful load reconstructs its bytes even when the high bytes are zero. -/
theorem load_contains (ok : load mem p n = some v) : Contains mem p (encode v n) := by
  induction n generalizing p v with
  | zero => simp [Contains,encode]
  | succ n ih =>
    rw [load] at ok
    obtain ⟨b,head,rest⟩ := Option.bind_eq_some.mp ok
    obtain ⟨w,tail,eq⟩ := Option.bind_eq_some.mp rest
    change some (b.toNat + 256*w) = some v at eq
    cases eq
    have bound : b.toNat < 256 := b.toNat_lt_size
    have low : UInt8.ofNat (b.toNat + 256*w) = b := by
      rw [← UInt8.toNat_inj,UInt8.toNat_ofNat]
      omega
    have high : (b.toNat + 256*w) / 256 = w := by omega
    rw [encode,low,high]
    intro i lt
    cases i with
    | zero => simpa using head
    | succ i =>
      rw [List.length_cons] at lt
      rw [List.getElem?_cons_succ]
      simpa [Nat.add_assoc,Nat.add_comm 1 i] using ih tail i (Nat.lt_of_succ_lt_succ lt)

theorem value_eq_iff (left : read mem policy p n = some (.value x))
    (right : read mem' policy' q n = some (.value y)) :
    x = y ↔ ∀ i < n, mem (p+i) = mem' (q+i) := by
  have l := (value_iff.mp left).2
  have r := (value_iff.mp right).2
  constructor
  · rintro rfl i lt
    have h : i < (encode x n).length := by rwa [encode_length]
    exact (load_contains l i h).trans (load_contains r i h).symm
  · intro bytes
    let allow : Policy := fun _ => none
    have same := transport (policy := allow) (policy' := allow) bytes (fun _ _ => rfl)
    have a : read mem allow p n = some (.value x) := value_iff.mpr ⟨fun _ _ => rfl,l⟩
    have b : read mem' allow q n = some (.value y) := value_iff.mpr ⟨fun _ _ => rfl,r⟩
    exact Result.value.inj (Option.some.inj (a.symm.trans (same.trans b)))

/-- Overlap is between physical addresses. Permissions can differ across
reads and their widths and starting addresses can differ. -/
theorem shared {i j width : Nat} (left : read mem policy p n = some (.value x))
    (right : read mem policy' q m = some (.value y)) (alias : p+i = q+j)
    (fit : i+width ≤ n) (fit' : j+width ≤ m) :
    ∀ t < width, ∃ b : UInt8, (encode x n)[i+t]? = some b ∧ (encode y m)[j+t]? = some b := by
  intro t lt
  have a : i+t < (encode x n).length := by rw [encode_length]; omega
  have b : j+t < (encode y m).length := by rw [encode_length]; omega
  have l := load_contains (value_iff.mp left).2 _ a
  have r := load_contains (value_iff.mp right).2 _ b
  rw [← Nat.add_assoc,alias,Nat.add_assoc] at l
  exact ⟨_,List.getElem?_eq_getElem a,r.symm.trans (l.trans (List.getElem?_eq_getElem a))⟩

end AbiLean.PageRead
