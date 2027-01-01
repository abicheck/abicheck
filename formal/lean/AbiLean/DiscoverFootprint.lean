/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverOverlay
import AbiLean.LiveConflict
import AbiLean.PageOrder
import AbiLean.FiniteViews

/-!
# Exact file offsets for final byte observations

Two mappings of the same file can give distinct virtual addresses the
same source offset. A write hides only the addressed copy. We compare
the final bytes under a fixed common list of writes, with no restriction
on overlaps or repeats. Addresses of reads and writes are absolute.

Minimality concerns equality checks on individual source bytes of
unrestricted payloads. Editing ELF metadata could invalidate the file
or change the mapping or relocation plan. Neither is varied here.
-/
namespace AbiLean.DiscoverFootprint
open GnuImage (Raw)
open DataMemory (Memory)
open DataPlan (Patch Covers applyAll)
open LiveSlices (Window)
open LiveConflict (Needed Mapped)
open LiveMap (fetch)
open DiscoverOverlay (byte)

def offset (va : Nat) := if va < 4096 then va else va-4096

def extent (size : Nat) := max (min 4096 size) (size-4096)

def Inside (size bias : Nat) (asked : Nat → Prop) :=
  ∀ a, asked a → bias ≤ a ∧ a < bias+size

def Unwritten (ps : List Patch) (a : Nat) := ∀ p ∈ ps, ¬ Covers p a

def Required (bias : Nat) (ps : List Patch) (asked : Nat → Prop) (i : Nat) :=
  ∃ a, asked a ∧ Unwritten ps a ∧ offset (a-bias) = i

def final (raw : Raw) (exec : Bool) (size bias : Nat) (ps : List Patch) :=
  applyAll (byte raw exec size bias) ps

variable {size bias i a : Nat} {ps : List Patch} {asked : Nat → Prop} {ws : List Window}
  {x y : Raw} {exec : Bool} {mem : Memory}

theorem at_offset (inside : bias ≤ a ∧ a < bias+size) (raw : Raw) (exec : Bool) :
    byte raw exec size bias a = raw[offset (a-bias)]? := by
  have loc := DiscoverOverlay.address (exec := exec) (bias := bias)
    (addr := a-bias) (size := size) (by omega)
  rw [Nat.add_sub_cancel' inside.1] at loc
  rw [byte,loc,offset]
  split <;> rfl

theorem Required.bound (span : Inside size bias asked) (req : Required bias ps asked i) :
    i < extent size := by
  obtain ⟨addr,hit,_,rfl⟩ := req
  have range := span addr hit
  unfold extent offset
  split <;> omega

/-- Equality of every observed byte (including missing bytes on short
files) is equivalent to testing only the required file offsets. -/
theorem pointwise_iff (span : Inside size bias asked) :
    (∀ a, asked a → final x exec size bias ps a = final y exec size bias ps a) ↔
      ∀ i, Required bias ps asked i → x[i]? = y[i]? := by
  constructor
  · rintro same _ ⟨addr,hit,away,rfl⟩
    have eq := same addr hit
    rwa [final,final,DataPlan.frame _ away,DataPlan.frame _ away,
      at_offset (span _ hit),at_offset (span _ hit)] at eq
  · intro same a hit
    unfold final
    rcases PageOrder.last_or_away ps a with ⟨p,last⟩ | away
    · rw [last.writes,last.writes]
    · rw [DataPlan.frame _ away,DataPlan.frame _ away,
        at_offset (span _ hit),at_offset (span _ hit)]
      exact same _ ⟨a,hit,away,rfl⟩

/-- Include an offset when at least one unmodified mapping of it is
observed. Each file offset is visited just once. -/
private def kept (bias : Nat) (ps : List Patch) (ws : List Window) (i : Nat) :=
  (i < 4096 ∧ Needed ws (bias+i) ∧ Unwritten ps (bias+i)) ∨
    (Needed ws (bias+4096+i) ∧ Unwritten ps (bias+4096+i))

private instance (bias ps ws i) : Decidable (kept bias ps ws i) := by
  unfold kept Needed Unwritten Covers
  infer_instance

def footprint (size bias : Nat) (ps : List Patch) (ws : List Window) : List Nat :=
  (List.range (extent size)).filter fun i => decide (kept bias ps ws i)

theorem sorted (size bias : Nat) (ps : List Patch) (ws : List Window) :
    (footprint size bias ps ws).Pairwise (· < ·) :=
  List.Pairwise.filter _ (List.pairwise_lt_range _)

theorem nodup (size bias : Nat) (ps : List Patch) (ws : List Window) :
    (footprint size bias ps ws).Nodup :=
  List.Pairwise.filter _ (List.nodup_range _)

theorem mem_iff (span : Inside size bias (Needed ws)) :
    i ∈ footprint size bias ps ws ↔ Required bias ps (Needed ws) i := by
  rw [footprint,List.mem_filter,List.mem_range,decide_eq_true_eq]
  constructor
  · rintro ⟨_,⟨lt,hit,away⟩ | ⟨hit,away⟩⟩
    · exact ⟨_,hit,away,by rw [Nat.add_sub_cancel_left,offset,if_pos lt]⟩
    · exact ⟨_,hit,away,by unfold offset; split <;> omega⟩
  · intro req
    refine ⟨req.bound span,?_⟩
    obtain ⟨addr,hit,away,eq⟩ := req
    have range := span addr hit
    unfold offset at eq
    split at eq
    · left
      rw [show bias+i = addr by omega]
      exact ⟨by omega,hit,away⟩
    · right
      rw [show bias+4096+i = addr by omega]
      exact ⟨hit,away⟩

def Fits (x : Raw) (indices : List Nat) := ∀ i ∈ indices, i < x.size

def Agree (x y : Raw) (indices : List Nat) := ∀ i ∈ indices, x[i]? = y[i]?

def EqualReads (left right : Memory) (ws : List Window) :=
  ∀ w ∈ ws, fetch left w.start w.size = fetch right w.start w.size

theorem profile_fits (ok : DiscoverOverlay.Profile x exec size)
    (span : Inside size bias (Needed ws)) (ps : List Patch) :
    Fits x (footprint size bias ps ws) := by
  obtain ⟨_,_,_,_⟩ := ok.bounds
  intro i mem
  have bound : i < extent size := ((mem_iff span).mp mem).bound span
  unfold extent at bound
  omega

private theorem present (span : Inside size bias (Needed ws))
    (fit : Fits x (footprint size bias ps ws)) (exec : Bool) :
    Mapped (final x exec size bias ps) ws := by
  intro w hit
  let m := final x exec size bias ps
  have total (j : Nat) (lt : j < w.size) : m (w.start+j) ≠ none := by
    have need : Needed ws (w.start+j) := ⟨w,hit,by omega,by omega⟩
    unfold m final
    rcases PageOrder.last_or_away ps (w.start+j) with ⟨p,last⟩ | away
    · rw [last.writes]
      exact PageOrder.byte_present last.member.2
    · have ok := fit _ ((mem_iff span).mpr ⟨_,need,away,rfl⟩)
      rw [DataPlan.frame _ away,at_offset (span _ need),Array.getElem?_eq_getElem ok]
      exact Option.some_ne_none _
  refine ⟨List.ofFn (fun j : Fin w.size => (m (w.start+j.val)).getD 0),
    LiveMap.fetch_iff.mpr ⟨List.length_ofFn _,?_⟩⟩
  intro j lt
  rw [List.length_ofFn] at lt
  obtain ⟨v,eq⟩ := Option.ne_none_iff_exists'.mp (total j lt)
  rw [List.getElem?_ofFn,dif_pos lt]
  exact eq.trans (by simp [eq])

/-- Equality of complete window reads. Only the first payload needs a
backing guarantee, and only at offsets that survive the writes. -/
theorem fetch_iff (span : Inside size bias (Needed ws))
    (fit : Fits x (footprint size bias ps ws)) :
    EqualReads (final x exec size bias ps) (final y exec size bias ps) ws ↔
      Agree x y (footprint size bias ps ws) := by
  have bytes : Agree x y (footprint size bias ps ws) ↔
      ∀ addr, Needed ws addr →
        final x exec size bias ps addr = final y exec size bias ps addr := by
    rw [pointwise_iff span]
    simp only [Agree,mem_iff span]
  rw [bytes]
  constructor
  · rintro same addr ⟨w,hit,lo,hi⟩
    obtain ⟨bs,ok⟩ := present span fit exec w hit
    have other := (same _ hit).symm.trans ok
    obtain ⟨len,left⟩ := LiveMap.fetch_iff.mp ok
    have right := (LiveMap.fetch_iff.mp other).2
    have bound : addr-w.start < bs.length := by omega
    have eq := (left _ bound).trans (right _ bound).symm
    rwa [Nat.add_sub_cancel' lo] at eq
  · intro same w hit
    apply LiveMap.fetch_congr
    exact fun j lt => same _ ⟨w,hit,by omega,by omega⟩

def check (x y : Raw) (size bias : Nat) (ps : List Patch) (ws : List Window) :=
  (footprint size bias ps ws).all fun i => x[i]? == y[i]?

theorem checked_bytes (span : Inside size bias (Needed ws)) (exec : Bool) :
    check x y size bias ps ws = true ↔
      ∀ addr, Needed ws addr →
        final x exec size bias ps addr = final y exec size bias ps addr := by
  rw [pointwise_iff span]
  simp only [check,List.all_eq_true,beq_iff_eq,mem_iff span]

theorem check_iff (span : Inside size bias (Needed ws))
    (fit : Fits x (footprint size bias ps ws)) (exec : Bool) :
    check x y size bias ps ws = true ↔
      EqualReads (final x exec size bias ps) (final y exec size bias ps) ws := by
  rw [fetch_iff span fit]
  simp only [check,List.all_eq_true,beq_iff_eq,Agree]

theorem edit (span : Inside size bias (Needed ws)) (fit : Fits x (footprint size bias ps ws))
    (exec : Bool) (need : i ∈ footprint size bias ps ws) :
    ∃ y : Raw, y.size = x.size ∧ x[i]? ≠ y[i]? ∧ (∀ j, i ≠ j → x[j]? = y[j]?) ∧
      ¬ EqualReads (final x exec size bias ps) (final y exec size bias ps) ws := by
  let v : UInt8 := if x[i]? = some 0 then 1 else 0
  let y := x.set i v (fit i need)
  have diff : x[i]? ≠ y[i]? := by
    rw [show y[i]? = some v from Array.getElem?_set_eq _ _ _ _]
    unfold v
    split
    · rename_i eq
      rw [eq]
      decide
    · assumption
  refine ⟨y,Array.size_set _ _ _ _,diff,?_,?_⟩
  · exact fun j ne => (Array.getElem?_set_ne _ _ _ _ ne).symm
  · exact fun same => diff ((fetch_iff span fit).mp same i need)

/-- Against any fixed, sufficiently backed payload, a list of equality
tests guarantees all reads for all same-length replacements exactly when
it includes every computed offset. -/
theorem minimal (span : Inside size bias (Needed ws))
    (fit : Fits x (footprint size bias ps ws)) (exec : Bool) (tests : List Nat) :
    (∀ y : Raw, y.size = x.size → Agree x y tests →
      EqualReads (final x exec size bias ps) (final y exec size bias ps) ws) ↔
    footprint size bias ps ws ⊆ tests := by
  constructor
  · intro sufficient i need
    by_cases checked : i ∈ tests
    · exact checked
    obtain ⟨y,same,_,elsewhere,change⟩ := edit span fit exec need
    apply False.elim
    apply change
    apply sufficient y same
    intro j hit
    exact elsewhere j (fun eq => checked (eq.symm ▸ hit))
  · intro includes y _ agrees
    exact (fetch_iff span fit).mpr (fun i need => agrees i (includes need))

theorem necessary (span : Inside size bias (Needed ws))
    (fit : Fits x (footprint size bias ps ws)) {tests : List Nat}
    (sufficient : ∀ y : Raw, y.size = x.size → Agree x y tests →
      EqualReads (final x exec size bias ps) (final y exec size bias ps) ws) :
    (footprint size bias ps ws).length ≤ tests.length :=
  FiniteViews.cardinality (nodup _ _ _ _) (fun _ h =>
    (minimal span fit exec tests).mp sufficient h)

/-- Repeated reads and an alias. One eight-byte write hides one copy
of file byte zero. Only the two writes together hide both copies. -/
theorem aliases :
    let ws : List Window := [⟨8192,1⟩,⟨12288,1⟩,⟨8192,1⟩]
    0 ∈ footprint 8192 8192 [⟨8192,1⟩] ws ∧
    0 ∈ footprint 8192 8192 [⟨12288,1⟩] ws ∧
    0 ∉ footprint 8192 8192 [⟨8192,1⟩,⟨12288,1⟩] ws := by
  simp only [footprint,List.mem_filter,List.mem_range]
  decide +kernel

end AbiLean.DiscoverFootprint
