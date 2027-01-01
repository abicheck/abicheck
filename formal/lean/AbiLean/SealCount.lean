/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealScript

/-!
# Exact hidden histories of the sealed-object script

A reached data provider contributes two relative writes in either
order. All other marks have at most one store. Distinctness is local to
one block: even if two providers had identical placements the lengths
of the intervening blocks fix all boundaries of a hidden history.
-/
namespace AbiLean.SealCount
open SealOrder (Block Possible hidden)
open SealScript (script)
open SealLookup (choose)
open OwnerPlacement (Bases)
open PhaseData (Inputs)
open DataPlan (Patch)

private def Simple : List Patch → Prop
  | [] | [_] => True
  | [p,q] => p ≠ q
  | _ => False

private def orders : List Patch → List (List Patch)
  | [p,q] => [[p,q],[q,p]]
  | ps => [ps]

private def combine (left right : List (List Patch)) :=
  left.flatMap fun ps => right.map (ps ++ ·)

private def enumerate {α : Type} : List (Block α) → List (List Patch)
  | [] => [[]]
  | b :: bs => combine (orders b.stores) (enumerate bs)

private def ways {α : Type} : List (Block α) → Nat
  | [] => 1
  | b :: bs => (orders b.stores).length * ways bs

variable {α : Type} {bs : List (Block α)} {ps qs : List Patch} {p q : Patch}

private theorem pair : ps.Perm [p,q] ↔ ps = [p,q] ∨ ps = [q,p] := by
  constructor
  · intro order
    cases ps with
    | nil => have := order.length_eq; contradiction
    | cons a rest =>
      have mem := order.mem_iff.mp (List.mem_cons_self a rest)
      rcases List.mem_cons.mp mem with rfl|hit
      · exact .inl (by rw [order.cons_inv.eq_singleton])
      · cases List.mem_singleton.mp hit
        have flip := order.trans (.swap _ _ [])
        exact .inr (by rw [flip.cons_inv.eq_singleton])
  · rintro (rfl|rfl)
    · exact .refl _
    · exact .swap _ _ _

private theorem order_iff (small : Simple ps) : qs ∈ orders ps ↔ qs.Perm ps := by
  match ps with
  | [] => simp [orders,List.perm_nil]
  | [p] => simp [orders,List.perm_singleton]
  | [p,q] => simp [orders,pair]
  | _::_::_::_ => exact small.elim

private theorem distinct (small : Simple ps) : (orders ps).Nodup := by
  match ps with
  | [] => simp [orders]
  | [p] => simp [orders]
  | [p,q] =>
    have ne : p ≠ q := small
    simp [orders,ne]
  | _::_::_::_ => exact small.elim

private theorem combine_length (left right : List (List Patch)) :
    (combine left right).length = left.length * right.length := by
  induction left with
  | nil => simp [combine]
  | cons head tail ih =>
    unfold combine at *
    rw [List.flatMap_cons,List.length_append,List.length_map,ih,List.length_cons,Nat.succ_mul,
      Nat.add_comm]

private theorem enumerate_length (bs : List (Block α)) : (enumerate bs).length = ways bs := by
  induction bs with
  | nil => rfl
  | cons head tail ih => rw [enumerate,combine_length,ih,ways]

private theorem nodup (small : ∀ b ∈ bs, Simple b.stores) : (enumerate bs).Nodup := by
  induction bs with
  | nil => simp [enumerate]
  | cons b bs ih =>
    have head := small b (List.mem_cons_self _ _)
    have tail := ih (fun a h => small a (List.mem_cons_of_mem _ h))
    rw [enumerate,combine]
    apply List.pairwise_flatMap.mpr
    refine ⟨?_,List.Pairwise.imp_of_mem ?_ (distinct head)⟩
    · intro a _
      exact List.pairwise_map.mpr (List.Pairwise.imp
        (fun {_ _} ne eq => ne (List.append_cancel_left eq)) tail)
    · intro a c ha hc ne x hx y hy eq
      obtain ⟨u,_,rfl⟩ := List.mem_map.mp hx
      obtain ⟨v,_,rfl⟩ := List.mem_map.mp hy
      have la := ((order_iff head).mp ha).length_eq
      have lc := ((order_iff head).mp hc).length_eq
      exact ne (List.append_inj_left eq (la.trans lc.symm))

private theorem enumeration (small : ∀ b ∈ bs, Simple b.stores) :
    ps ∈ enumerate bs ↔ Possible bs ps := by
  induction bs generalizing ps with
  | nil => simp [enumerate,SealOrder.possible_iff,SealOrder.Chunks]
  | cons b bs ih =>
    have head := small b (List.mem_cons_self _ _)
    have tail := fun a h => small a (List.mem_cons_of_mem _ h)
    rw [enumerate,combine,List.mem_flatMap]
    constructor
    · rintro ⟨front,order,rest⟩
      obtain ⟨more,member,rfl⟩ := List.mem_map.mp rest
      obtain ⟨es,run,rfl⟩ := (ih tail).mp member
      refine ⟨_,.cons ((order_iff head).mp order) run,?_⟩
      rw [hidden,SealOrder.hidden_append,SealOrder.hidden_stores]
    · rintro ⟨es,run,rfl⟩
      cases run with
      | @cons _ _ front rest order ok =>
        rw [hidden,SealOrder.hidden_append,SealOrder.hidden_stores]
        exact ⟨front,(order_iff head).mpr order,
          List.mem_map_of_mem _ ((ih tail).mpr ⟨rest,ok,rfl⟩)⟩

private theorem relative_simple (d : AliasFiles.Data) (base : Nat) :
    Simple (SealLookup.relative d base) := by
  rw [SealLookup.relative,Simple]
  intro eq
  have bad := congrArg Patch.addr eq
  simp at bad

private theorem simple_nil : Simple [] := True.intro
private theorem simple_single (p : Patch) : Simple [p] := True.intro

private theorem script_simple (b : Bases) (i : Option Inputs) :
    ∀ a ∈ script b i, Simple a.stores := by
  cases i with
  | none => simp [script,SealScript.emit,Simple]
  | some x =>
    rw [script]
    generalize choose x = d
    rcases x with ⟨_,_,_|_⟩ <;> rcases d with ⟨_,_,stop⟩ <;> cases stop <;>
      simp [SealScript.stages,SealScript.checks,SealScript.optional,SealScript.emit,
        List.forall_mem_cons,simple_nil,simple_single,relative_simple]

/-- The partial trace reaches only the required provider. The earlier
provider runs its own pair of relocations only after both reader bindings. -/
def count : Option Inputs → Nat
  | none => 1
  | some x => match (choose x).stop with
    | .version => 1
    | .missingPeer | .missingSlot => 2
    | .ready .. => if x.extra.isSome then 4 else 2

private theorem script_count (b : Bases) (i : Option Inputs) :
    ways (script b i) = count i := by
  cases i with
  | none => rfl
  | some x =>
    rw [script,count]
    generalize choose x = d
    rcases x with ⟨_,_,_|_⟩ <;> rcases d with ⟨_,_,stop⟩ <;> cases stop <;>
      simp only [SealScript.stages,SealScript.checks,SealScript.optional,SealScript.emit,
        List.cons_append,List.nil_append,ways,orders,SealLookup.relative,List.length_cons,
        List.length_nil] <;> rfl

def histories (b : Bases) (i : Option Inputs) : List (List Patch) := enumerate (script b i)

theorem enumerated (b : Bases) (i : Option Inputs) :
    (histories b i).Nodup ∧ (histories b i).length = count i ∧
      ∀ ps, ps ∈ histories b i ↔ Possible (script b i) ps :=
  ⟨nodup (script_simple b i),(enumerate_length _).trans (script_count b i),
    fun _ => enumeration (script_simple b i)⟩

theorem exact_count (b : Bases) (x : Inputs) :
    ∃ hs : List (List Patch), hs.Nodup ∧ hs.length = count (some x) ∧
      ∀ ps, ps ∈ hs ↔ Possible (script b (some x)) ps :=
  ⟨histories b (some x),enumerated b (some x)⟩

theorem absent (b : Bases) :
    ∃ hs : List (List Patch), hs.Nodup ∧ hs.length = 1 ∧
      ∀ ps, ps ∈ hs ↔ Possible (script b none) ps :=
  ⟨histories b none,enumerated b none⟩

/-- A list that covers all feasible histories needs at least this many
entries, even if it is allowed to include duplicates or infeasible rows. -/
theorem minimum {b : Bases} {i : Option Inputs} {hs : List (List Patch)}
    (full : ∀ ps, Possible (script b i) ps → ps ∈ hs) : count i ≤ hs.length := by
  obtain ⟨distinct,len,mem⟩ := enumerated b i
  rw [← len]
  exact FiniteViews.cardinality distinct (fun ps hit => full ps ((mem ps).mp hit))

theorem maximum {b : Bases} {i : Option Inputs} {hs : List (List Patch)}
    (distinct : hs.Nodup) (sound : ∀ ps ∈ hs, Possible (script b i) ps) :
    hs.length ≤ count i := by
  obtain ⟨_,len,mem⟩ := enumerated b i
  rw [← len]
  exact FiniteViews.cardinality distinct (fun ps hit => (mem ps).mpr (sound ps hit))

end AbiLean.SealCount
