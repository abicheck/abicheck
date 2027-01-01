/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimePage
import AbiLean.DataPlan

/-!
# Relocation stores, including their effects on private pages

Project the common ordered patch list onto one DSO mapping. Other
images may have no mapping here. A byte store absent from this
projection leaves the image unchanged. This projection is for replay
of already established stores, not an execution rule for writing a hole.
-/
namespace AbiLean.LifetimePatches
open LifetimeVM (State Page page peek store)
open DataMemory (Memory encode)
open DataPlan (Patch applyAll)

def deposit (s : State UInt8) (a : Nat) (v : UInt8) :=
  match s.pages (page a) with
  | none => s
  | some p => store s p a v

def putBytes (s : State UInt8) (a : Nat) : List UInt8 → State UInt8
  | [] => s
  | v :: vs => putBytes (deposit s a v) (a+1) vs

def replay (s : State UInt8) : List Patch → State UInt8
  | [] => s
  | p :: ps => replay (putBytes s p.addr (encode p.value 8)) ps

def Untouched (a : Nat) (ps : List Patch) :=
  ∀ p ∈ ps, ∀ j < 8, page (p.addr+j) ≠ page a

variable {s : State UInt8} {a b k i : Nat} {r : Page UInt8} {bytes : List UInt8}

theorem deposited (atPage : s.pages (page b) = some r) (a : Nat) (v : UInt8) :
    (∃ t, (deposit s a v).pages (page b) = some t) ∧
    peek (deposit s a v) b = if b = a then some v else peek s b := by
  unfold deposit
  cases source : s.pages (page a) with
  | none =>
    have ne : b ≠ a := by rintro rfl; rw [atPage] at source; contradiction
    exact ⟨⟨_,atPage⟩,(if_neg ne).symm⟩
  | some p =>
    refine ⟨?_,LifetimePage.private_byte source b v⟩
    by_cases same : page b = page a <;> simp [store,LifetimeHandles.put,same,atPage]

theorem following (s : State UInt8) (a b k i : Nat) (v : UInt8) :
    LifetimePage.Follows (deposit s a v) b k i ↔
      LifetimePage.Follows s b k i ∧ page a ≠ page b := by
  by_cases same : page a = page b
  · unfold deposit
    rw [same]
    cases source : s.pages (page b) <;>
      simp [LifetimePage.Follows,source,store,LifetimeHandles.put,same,Page.freeze]
  · cases hit : s.pages (page a) <;>
      simp [deposit,hit,LifetimePage.Follows,store,LifetimeHandles.put,same,Ne.symm same]

private theorem put_byte (atPage : s.pages (page b) = some r) (a : Nat) (vs : List UInt8) :
    (∃ t, (putBytes s a vs).pages (page b) = some t) ∧
    peek (putBytes s a vs) b =
      if b < a ∨ a+vs.length ≤ b then peek s b else vs[b-a]? := by
  induction vs generalizing s r a with
  | nil => exact ⟨⟨_,atPage⟩,(if_pos (by simp; omega)).symm⟩
  | cons v vs ih =>
    obtain ⟨⟨t,mapped⟩,value⟩ := deposited atPage a v
    obtain ⟨still,eq⟩ := ih mapped (a+1)
    refine ⟨still,?_⟩
    rw [putBytes,eq,value,List.length_cons]
    by_cases before : b < a
    · rw [if_pos (by omega),if_neg (by omega),if_pos (by omega)]
    by_cases first : b = a
    · subst b
      rw [if_pos (by omega),if_pos rfl,if_neg (by omega),Nat.sub_self]
      simp
    rw [if_neg first,show b-a = (b-(a+1))+1 by omega,List.getElem?_cons_succ]
    split
    · rw [if_pos (by omega)]
    · rw [if_neg (by omega)]

private theorem put_follow (s : State UInt8) (a b k i : Nat) (vs : List UInt8) :
    LifetimePage.Follows (putBytes s a vs) b k i ↔
    LifetimePage.Follows s b k i ∧ ∀ j < vs.length, page (a+j) ≠ page b := by
  induction vs generalizing s a with
  | nil => simp [putBytes]
  | cons v vs ih =>
    rw [putBytes,ih,following,List.length_cons]
    constructor
    · rintro ⟨⟨seen,ne⟩,tail⟩
      refine ⟨seen,?_⟩
      intro j lt
      cases j with
      | zero => exact ne
      | succ j => rw [show a+j.succ = a+1+j by omega]; exact tail j (by omega)
    · rintro ⟨seen,all⟩
      refine ⟨⟨seen,all 0 (by omega)⟩,?_⟩
      intro j lt
      rw [show a+1+j = a+(j+1) by omega]
      exact all _ (by omega)

theorem byte (atPage : s.pages (page b) = some r) (ps : List Patch) (m : Memory)
    (same : peek s b = m b) : peek (replay s ps) b = applyAll m ps b := by
  induction ps generalizing s r m with
  | nil => exact same
  | cons p ps ih =>
    obtain ⟨⟨t,mapped⟩,value⟩ := put_byte atPage p.addr (encode p.value 8)
    rw [replay,applyAll]
    apply ih mapped
    rwa [DataMemory.encode_length,same] at value

theorem clean_iff (s : State UInt8) (ps : List Patch) (a k i : Nat) :
    LifetimePage.Follows (replay s ps) a k i ↔
    LifetimePage.Follows s a k i ∧ Untouched a ps := by
  induction ps generalizing s with
  | nil => simp [replay,Untouched]
  | cons p ps ih =>
    rw [replay,ih,put_follow,DataMemory.encode_length]
    simp [Untouched,and_assoc]

theorem same_files (s : State UInt8) (ps : List Patch) : (replay s ps).files = s.files := by
  have put (s : State UInt8) (a : Nat) (vs : List UInt8) : (putBytes s a vs).files = s.files := by
    induction vs generalizing s a with
    | nil => rfl
    | cons v vs ih =>
      rw [putBytes,ih]
      unfold deposit
      split <;> rfl
  induction ps generalizing s with
  | nil => rfl
  | cons p ps ih => rw [replay,ih,put]

end AbiLean.LifetimePatches
