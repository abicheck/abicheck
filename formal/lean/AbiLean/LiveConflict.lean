/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveLoop
import AbiLean.LiveSlices
import AbiLean.LiveMap

/-!
# Exact byte stability of absolute metadata windows

Only bytes covered by a patch need to be tested. The checker permits
overlapping windows and stores. A discrepancy can be exposed by moving
one patch to the start of a permutation. For initially mapped windows
that discrepancy changes an actual fetch, even if a later store would
restore the original bytes. This tests byte equality, which is stronger
than preservation of the decoded meaning of the tables.
-/
namespace AbiLean.LiveConflict
open LiveSlices (Window)
open LiveMap (fetch fetch_iff fetch_congr)
open LiveLoop (Stable Conflict)
open DataMemory (Memory write encode)
open DataPlan (Patch Covers applyAll)

def Needed (ws : List Window) (x : Nat) :=
  ∃ w ∈ ws, w.start ≤ x ∧ x < w.start+w.size

def Mapped (mem : Memory) (ws : List Window) :=
  ∀ w ∈ ws, ∃ bs, fetch mem w.start w.size = some bs

structure Evidence where
  patch : Patch
  window : Window
  addr : Nat
  deriving Repr, DecidableEq

def Exposes (mem : Memory) (ws : List Window) (ps : List Patch) (e : Evidence) : Prop :=
  e.patch ∈ ps ∧ e.window ∈ ws ∧ e.window.start ≤ e.addr ∧
  e.addr < e.window.start+e.window.size ∧ Covers e.patch e.addr ∧
  write mem e.patch.addr e.patch.value e.addr ≠ mem e.addr

private def covering (ws : List Window) (x : Nat) :=
  ws.find? (fun w => decide (w.start ≤ x ∧ x < w.start+w.size))

private def probe (mem : Memory) (ws : List Window) (p : Patch) (i : Nat) :
    Option Evidence := do
  let x := p.addr+i
  let w ← covering ws x
  if (encode p.value 8)[i]? = mem x then none else some ⟨p,w,x⟩

/-- Scan the eight bytes of each store. Consult memory only for those
bytes belonging to at least one window. -/
def diagnose (mem : Memory) (ws : List Window) (ps : List Patch) :=
  ps.findSome? fun p => (List.range 8).findSome? (probe mem ws p)

def check (mem : Memory) (ws : List Window) (ps : List Patch) : Bool :=
  (diagnose mem ws ps).isNone

variable {mem : Memory} {ws : List Window} {ps : List Patch} {p : Patch}
  {w : Window} {e : Evidence} {x i n : Nat}

def relocate (bias : Nat) (ws : List Window) : List Window :=
  ws.map fun w => ⟨bias+w.start,w.size⟩

theorem Mapped.of_available {i : GnuImage.Image} {bias : Nat}
    (maps : LiveMap.Maps mem i bias) (ready : LiveSlices.Available i ws) :
    Mapped mem (relocate bias ws) := by
  intro w member
  obtain ⟨v,hit,rfl⟩ := List.mem_map.mp member
  obtain ⟨bs,read⟩ := ready v hit
  exact ⟨bs,maps read⟩

theorem Mapped.append {vs : List Window} (a : Mapped mem ws) (b : Mapped mem vs) :
    Mapped mem (ws ++ vs) := by
  intro w member
  exact (List.mem_append.mp member).elim (a w) (b w)

theorem needed_append {vs : List Window} :
    Needed (ws ++ vs) x ↔ Needed ws x ∨ Needed vs x := by
  simp only [Needed,List.mem_append]
  constructor
  · rintro ⟨w,hit,inside⟩
    exact hit.elim (fun m => .inl ⟨w,m,inside⟩) (fun m => .inr ⟨w,m,inside⟩)
  · rintro (⟨w,m,inside⟩|⟨w,m,inside⟩)
    · exact ⟨w,.inl m,inside⟩
    · exact ⟨w,.inr m,inside⟩

theorem needed_relocate {bias : Nat} :
    Needed (relocate bias ws) x ↔ ∃ w ∈ ws, ∃ j < w.size, x = bias+w.start+j := by
  constructor
  · rintro ⟨_,hit,lo,hi⟩
    obtain ⟨w,mem,rfl⟩ := List.mem_map.mp hit
    dsimp only at lo hi
    exact ⟨w,mem,x-(bias+w.start),by omega,by omega⟩
  · rintro ⟨w,mem,j,lt,rfl⟩
    exact ⟨_,List.mem_map_of_mem _ mem,by dsimp; omega,by dsimp; omega⟩

private theorem covered (hit : covering ws x = some w) :
    w ∈ ws ∧ w.start ≤ x ∧ x < w.start+w.size := by
  have overlap := List.find?_some hit
  exact ⟨List.mem_of_find?_eq_some hit,of_decide_eq_true overlap⟩

private theorem probe_none :
    probe mem ws p i = none ↔
      (Needed ws (p.addr+i) → (encode p.value 8)[i]? = mem (p.addr+i)) := by
  cases hit : covering ws (p.addr+i) with
  | none =>
    have outside : ¬ Needed ws (p.addr+i) := by
      rintro ⟨w,hw,range⟩
      exact (List.find?_eq_none.mp hit) w hw (decide_eq_true range)
    simp [probe,hit,outside]
  | some w =>
    have inside : Needed ws (p.addr+i) := ⟨w,covered hit⟩
    simp [probe,hit,inside]

theorem check_iff : check mem ws ps = true ↔ Stable mem (Needed ws) ps := by
  rw [LiveLoop.stable_iff]
  simp only [check,Option.isNone_iff_eq_none,diagnose,List.findSome?_eq_none_iff,
    List.mem_range,probe_none]
  constructor
  · rintro same ⟨q,member,addr,need,cov,ne⟩
    unfold Covers at cov
    have eq : q.addr+(addr-q.addr) = addr := by omega
    have hit := same q member (addr-q.addr) (by omega) (by rwa [eq])
    rw [eq] at hit
    exact ne hit
  · intro ok q member k lt need
    apply Classical.byContradiction
    intro diff
    exact ok ⟨q,member,q.addr+k,need,by unfold Covers; omega,by
      rw [Nat.add_sub_cancel_left]
      exact diff⟩

theorem conflict_iff : check mem ws ps = false ↔ Conflict mem (Needed ws) ps := by
  rw [← Bool.not_eq_true,check_iff,LiveLoop.stable_iff,Classical.not_not]

theorem diagnosed (hit : diagnose mem ws ps = some e) : Exposes mem ws ps e := by
  obtain ⟨_,q,_,rfl,scan,_⟩ := List.findSome?_eq_some_iff.mp hit
  obtain ⟨a,k,b,eq,found,_⟩ := List.findSome?_eq_some_iff.mp scan
  have lt : k < 8 := List.mem_range.mp (by rw [eq]; simp)
  obtain ⟨window,cover,result⟩ := Option.bind_eq_some.mp found
  obtain ⟨inList,lo,hi⟩ := covered cover
  split at result
  · contradiction
  · rename_i ne
    cases Option.some.inj result
    refine ⟨by simp,inList,lo,hi,?_,?_⟩
    · change Covers q (q.addr+k)
      unfold Covers
      omega
    · change write mem q.addr q.value (q.addr+k) ≠ mem (q.addr+k)
      rw [write,if_neg (by omega),Nat.add_sub_cancel_left]
      exact ne

theorem counterexample (bad : check mem ws ps = false) :
    ∃ e, diagnose mem ws ps = some e ∧ Exposes mem ws ps e := by
  cases hit : diagnose mem ws ps with
  | none => simp [check,hit] at bad
  | some found => exact ⟨found,rfl,diagnosed hit⟩

private theorem fetch_defined (full : ∀ k < n, mem (x+k) ≠ none) :
    ∃ bs, fetch mem x n = some bs := by
  induction n generalizing x with
  | zero => exact ⟨[],rfl⟩
  | succ n ih =>
    obtain ⟨head,first⟩ := Option.ne_none_iff_exists'.mp (full 0 (Nat.succ_pos _))
    have rest (j : Nat) (lt : j < n) : mem (x+1+j) ≠ none := by
      simpa only [Nat.add_assoc,Nat.add_comm 1 j] using full (j+1) (Nat.succ_lt_succ lt)
    obtain ⟨tail,hit⟩ := ih rest
    exact ⟨head :: tail,by simp [fetch,show mem x = some head from first,hit]⟩

private theorem written {bs : DsoLoad.Bytes} (ok : fetch mem x n = some bs) (p : Patch) :
    ∃ after, fetch (write mem p.addr p.value) x n = some after := by
  obtain ⟨len,known⟩ := fetch_iff.mp ok
  apply fetch_defined
  intro j lt
  rw [write]
  split
  · have bound : j < bs.length := by rwa [len]
    rw [known j bound,List.getElem?_eq_getElem bound]
    exact Option.some_ne_none _
  · rw [List.getElem?_eq_getElem (by rw [DataMemory.encode_length]; omega)]
    exact Option.some_ne_none _

theorem Exposes.changed (bad : Exposes mem ws ps e) (mapped : Mapped mem ws) :
    ∃ before after, fetch mem e.window.start e.window.size = some before ∧
      fetch (write mem e.patch.addr e.patch.value) e.window.start e.window.size = some after ∧
      before ≠ after := by
  obtain ⟨_,hw,lo,hi,_,ne⟩ := bad
  obtain ⟨before,old⟩ := mapped _ hw
  obtain ⟨after,new⟩ := written old e.patch
  refine ⟨before,after,old,new,?_⟩
  rintro rfl
  obtain ⟨len,previous⟩ := fetch_iff.mp old
  have now := (fetch_iff.mp new).2
  have lt : e.addr-e.window.start < before.length := by omega
  have eq := (now _ lt).trans (previous _ lt).symm
  rw [Nat.add_sub_cancel' lo] at eq
  exact ne eq

private theorem stable_fetch (good : check mem ws ps = true) {front back : List Patch}
    (perm : (front ++ back).Perm ps) (hw : w ∈ ws) :
    fetch (applyAll mem front) w.start w.size = fetch mem w.start w.size := by
  apply fetch_congr
  intro i lt
  exact check_iff.mp good front back perm _ ⟨w,hw,by omega,by omega⟩

/-- Every failure can be observed after the first store of some ordering.
Both complete byte lists exist. A missing byte in an initially unbacked
window could otherwise hide a discrepancy behind a failed fetch. -/
theorem failure_iff (mapped : Mapped mem ws) :
    check mem ws ps = false ↔
      ∃ p rest, (p :: rest).Perm ps ∧ ∃ w ∈ ws, ∃ before after,
        fetch mem w.start w.size = some before ∧
        fetch (write mem p.addr p.value) w.start w.size = some after ∧ before ≠ after := by
  constructor
  · intro bad
    obtain ⟨e,_,hit⟩ := counterexample bad
    exact ⟨e.patch,_,(List.perm_cons_erase hit.1).symm,e.window,hit.2.1,hit.changed mapped⟩
  · rintro ⟨p,rest,perm,w,hw,before,after,old,new,ne⟩
    rw [← Bool.not_eq_true]
    intro ok
    have same := stable_fetch (front := [p]) (back := rest) ok perm hw
    exact ne (Option.some.inj (old.symm.trans (same.symm.trans new)))

theorem fetches_iff (mapped : Mapped mem ws) :
    check mem ws ps = true ↔ ∀ front back, (front ++ back).Perm ps →
      ∀ w ∈ ws, fetch (applyAll mem front) w.start w.size = fetch mem w.start w.size := by
  constructor
  · exact fun ok _ _ perm _ hw => stable_fetch ok perm hw
  · intro all
    cases result : check mem ws ps with
    | true => rfl
    | false =>
      obtain ⟨p,rest,perm,w,hw,before,after,old,new,ne⟩ := (failure_iff mapped).mp result
      have same := all [p] rest perm w hw
      exact False.elim (ne (Option.some.inj (old.symm.trans (same.symm.trans new))))

/-- The final byte of the store is the first byte of the window. A change
at byte zero of the same store is outside the window. -/
theorem boundary :
    let zero : Memory := fun _ => some 0
    let fields : List Window := [⟨15,2⟩]
    check zero fields [⟨8,2^56⟩] = false ∧
    diagnose zero fields [⟨8,2^56⟩] = some ⟨⟨8,2^56⟩,⟨15,2⟩,15⟩ ∧
    fetch (write zero 8 (2^56)) 15 2 = some [1,0] ∧
    check zero fields [⟨8,1⟩] = true ∧
    fetch (write zero 8 1) 15 2 = some [0,0] := by decide

/-- Comparing only the final memory would miss a temporary change. -/
theorem restored :
    let zero : Memory := fun _ => some 0
    let ps : List Patch := [⟨8,2^56⟩,⟨8,0⟩]
    check zero [⟨15,2⟩] ps = false ∧
    fetch (applyAll zero ps) 15 2 = fetch zero 15 2 := by decide

/-- Initial availability matters for whole-window observations. -/
theorem unbacked :
    let empty : Memory := fun _ => none
    check empty [⟨15,2⟩] [⟨8,0⟩] = false ∧
    fetch empty 15 2 = none ∧ fetch (write empty 8 0) 15 2 = none := by decide

end AbiLean.LiveConflict
