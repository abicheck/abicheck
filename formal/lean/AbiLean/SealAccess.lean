/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealOrder

/-!
# Page permissions along a marked write history

A sealing mark protects the indicated 4096 bytes from that point on.
Earlier stores remain legal. The forward checker keeps the pages already
sealed and reports a specific shared byte on the first rejected store.
The declarative rule looks instead at the stores following each mark.
There is no alignment or separation hypothesis.
-/
namespace AbiLean.SealAccess
open DataMemory (Apart)
open DataPlan (Patch)
open SealOrder (Block Realizes hidden canonical)

variable {α : Type}

def Permitted (page : α → Option Nat) : List (Sum α Patch) → Prop
  | [] => True
  | .inr _ :: es => Permitted page es
  | .inl a :: es =>
    (∀ addr, page a = some addr → ∀ p ∈ hidden es, Apart addr 4096 p.addr 8) ∧
      Permitted page es

variable {page : α → Option Nat} {a : α} {addr : Nat} {p : Patch}
  {bs : List (Block α)} {es : List (Sum α Patch)}

@[simp] theorem allowed_nil (page : α → Option Nat) : Permitted page [] := by
  exact True.intro

@[simp] theorem allowed_mark (h : page a = none) :
    Permitted page (.inl a :: es) ↔ Permitted page es := by simp [Permitted,h]

@[simp] theorem allowed_store :
    Permitted page (.inr p :: es) ↔ Permitted page es := Iff.rfl

@[simp] theorem allowed_seal (h : page a = some addr) :
    Permitted page (.inl a :: es) ↔
      (∀ p ∈ hidden es, Apart addr 4096 p.addr 8) ∧ Permitted page es := by
  simp [Permitted,h]

@[simp] theorem allowed_stores (ps : List Patch) :
    Permitted page (ps.map Sum.inr ++ es) ↔ Permitted page es := by
  induction ps with
  | nil => rfl
  | cons p ps ih => exact ih

/-- All permutations *within* one block obey exactly the same permission
constraints. Earlier barriers constrain the entire block. -/
theorem invariant (run : Realizes bs es) :
    Permitted page es ↔ Permitted page (canonical bs) := by
  induction run with
  | nil => rfl
  | @cons b bs ps es order tail ih =>
    change _ ↔ Permitted page (.inl b.mark :: (b.stores.map Sum.inr ++ canonical bs))
    rw [Permitted,Permitted,allowed_stores,allowed_stores,ih]
    have perm : (hidden (ps.map Sum.inr ++ es)).Perm
        (hidden (b.stores.map Sum.inr ++ canonical bs)) := by
      rw [SealOrder.hidden_append,SealOrder.hidden_append,SealOrder.hidden_stores,
        SealOrder.hidden_stores,SealOrder.canonical_hidden]
      exact order.append tail.hidden_perm
    simp only [perm.mem_iff]

structure Witness (α : Type) where
  mark : α
  addr : Nat
  store : Patch
  byte : Nat
  deriving DecidableEq, Repr

def Exposes (page : α → Option Nat) (es : List (Sum α Patch)) (w : Witness α) :=
  (∃ front rest, es = front ++ .inr w.store :: rest ∧ Sum.inl w.mark ∈ front) ∧
    page w.mark = some w.addr ∧
    w.addr ≤ w.byte ∧ w.byte < w.addr+4096 ∧
    w.store.addr ≤ w.byte ∧ w.byte < w.store.addr+8

/-- A page overlaps a store exactly when the two open upper bounds
both exceed the other interval's starting address. -/
private def conflict (seen : List (α × Nat)) (p : Patch) :=
  seen.find? (fun s => decide (s.2 < p.addr+8 ∧ p.addr < s.2+4096))

def scan (page : α → Option Nat) :
    List (α × Nat) → List (Sum α Patch) → Option (Witness α)
  | _,[] => none
  | seen,.inl a :: es =>
    match page a with
    | none => scan page seen es
    | some addr => scan page ((a,addr)::seen) es
  | seen,.inr p :: es =>
    match conflict seen p with
    | none => scan page seen es
    | some (a,addr) => some ⟨a,addr,p,max addr p.addr⟩

def diagnose (page : α → Option Nat) (es : List (Sum α Patch)) := scan page [] es

def check (page : α → Option Nat) (es : List (Sum α Patch)) : Bool :=
  (diagnose page es).isNone

variable {seen : List (α × Nat)} {w : Witness α}

private theorem no_conflict :
    conflict seen p = none ↔ ∀ s ∈ seen, Apart s.2 4096 p.addr 8 := by
  unfold conflict
  rw [List.find?_eq_none]
  simp only [decide_eq_true_eq,Apart]
  constructor <;> intro h s hit <;> have := h s hit <;> omega

theorem scan_iff : scan page seen es = none ↔
    (∀ p ∈ hidden es, ∀ s ∈ seen, Apart s.2 4096 p.addr 8) ∧ Permitted page es := by
  induction es generalizing seen with
  | nil => simp [scan,hidden]
  | cons event es ih =>
    cases event with
    | inl a =>
      cases h : page a with
      | none => simp only [scan,h,hidden,allowed_mark h,ih]
      | some addr =>
        simp only [scan,h,hidden,allowed_seal h,ih,List.forall_mem_cons,forall_and]
        exact and_assoc.trans (and_left_comm)
    | inr p =>
      rw [scan,hidden,allowed_store,List.forall_mem_cons,← no_conflict]
      cases hit : conflict seen p with
      | none => simp [ih]
      | some pair => cases pair; simp

theorem check_iff : check page es = true ↔ Permitted page es := by
  simp [check,diagnose,scan_iff]

private theorem scan_found {front : List (Sum α Patch)}
    (past : ∀ s ∈ seen, Sum.inl s.1 ∈ front ∧ page s.1 = some s.2)
    (hit : scan page seen es = some w) : Exposes page (front ++ es) w := by
  induction es generalizing front seen with
  | nil => contradiction
  | cons event es ih =>
    rw [show front ++ event :: es = (front ++ [event]) ++ es by simp]
    have more (s : α × Nat) (hs : s ∈ seen) :
        Sum.inl s.1 ∈ front ++ [event] ∧ page s.1 = some s.2 :=
      ⟨List.mem_append_left _ (past s hs).1,(past s hs).2⟩
    cases event with
    | inl a =>
      cases eq : page a with
      | none =>
        simp only [scan,eq] at hit
        exact ih more hit
      | some addr =>
        simp only [scan,eq] at hit
        refine ih ?_ hit
        intro s hs
        rcases List.mem_cons.mp hs with rfl|prev
        · exact ⟨by simp,eq⟩
        · exact more s prev
    | inr p =>
      cases eq : conflict seen p with
      | none =>
        simp only [scan,eq] at hit
        exact ih more hit
      | some pair =>
        obtain ⟨a,addr⟩ := pair
        simp only [scan,eq,Option.some.injEq] at hit
        subst w
        obtain ⟨mark,active⟩ := past _ (List.mem_of_find?_eq_some eq)
        have detected := List.find?_some eq
        have overlap : addr < p.addr+8 ∧ p.addr < addr+4096 :=
          of_decide_eq_true detected
        exact ⟨⟨front,es,by simp,mark⟩,active,by dsimp; omega⟩

theorem diagnosed (hit : diagnose page es = some w) : Exposes page es w :=
  scan_found (front := []) (seen := []) (by simp) hit

theorem check_invariant (run : Realizes bs es) :
    check page es = check page (canonical bs) := by
  rw [Bool.eq_iff_iff,check_iff,check_iff,invariant run]

private theorem prefix_found (hit : scan page seen es = some w) :
    ∃ front rest, es = front ++ .inr w.store :: rest ∧
      scan page seen front = none ∧ scan page seen (front ++ [.inr w.store]) = some w := by
  induction es generalizing seen with
  | nil => contradiction
  | cons event es ih =>
    cases event with
    | inl a =>
      cases eq : page a <;> simp only [scan,eq] at hit
      all_goals
        obtain ⟨front,rest,rfl,ok,found⟩ := ih hit
        exact ⟨.inl a :: front,rest,rfl,by simp [scan,eq,ok,found]⟩
    | inr p =>
      cases eq : conflict seen p with
      | none =>
        simp only [scan,eq] at hit
        obtain ⟨front,rest,rfl,ok,found⟩ := ih hit
        exact ⟨.inr p :: front,rest,rfl,by simp [scan,eq,ok,found]⟩
      | some pair =>
        cases pair
        simp only [scan,eq,Option.some.injEq] at hit
        subst w
        exact ⟨[],es,rfl,rfl,by simp [scan,eq]⟩

theorem first_rejected (hit : diagnose page es = some w) :
    ∃ front rest, es = front ++ .inr w.store :: rest ∧
      Permitted page front ∧ Exposes page (front ++ [.inr w.store]) w := by
  obtain ⟨front,rest,eq,ok,bad⟩ := prefix_found (seen := []) hit
  exact ⟨front,rest,eq,(scan_iff.mp ok).2,diagnosed bad⟩

private theorem suffix {front : List (Sum α Patch)}
    (ok : Permitted page (front ++ es)) : Permitted page es := by
  induction front with
  | nil => exact ok
  | cons event front ih =>
    cases event with
    | inl a => exact ih ok.2
    | inr p => exact ih ok

theorem Exposes.forbidden (e : Exposes page es w) : ¬ Permitted page es := by
  obtain ⟨⟨front,rest,rfl,hit⟩,active,lo,hi,first,last⟩ := e
  obtain ⟨start,mid,rfl⟩ := List.mem_iff_append.mp hit
  intro ok
  rw [List.append_assoc,List.cons_append] at ok
  have after := (allowed_seal active).mp (suffix (front := start) ok)
  have apart := after.1 w.store (by rw [SealOrder.hidden_append,hidden]; simp)
  unfold Apart at apart
  omega

theorem counterexample (bad : check page es = false) :
    ∃ w, diagnose page es = some w ∧ Exposes page es w := by
  cases eq : diagnose page es with
  | none => simp [check,eq] at bad
  | some w => exact ⟨w,rfl,diagnosed eq⟩

theorem rejected_iff : check page es = false ↔ ∃ w, Exposes page es w := by
  constructor
  · intro bad
    obtain ⟨w,_,hit⟩ := counterexample bad
    exact ⟨w,hit⟩
  · rintro ⟨_,bad⟩
    rw [← Bool.not_eq_true,check_iff]
    exact bad.forbidden

/-- A store ending exactly at the start of the page is allowed. Moving
it forward one byte causes a violation only after the mark. -/
theorem edge :
    let page : Nat → Option Nat := some
    let p : Patch := ⟨4089,0⟩
    check page [.inr p,.inl 4096,.inr ⟨4088,0⟩,.inr ⟨8192,0⟩] = true ∧
    diagnose page [.inl 4096,.inr p] = some ⟨4096,4096,p,4096⟩ := by decide

end AbiLean.SealAccess
