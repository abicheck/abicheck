/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerFiles
import AbiLean.OwnerPlacement

/-!
# File-backed reads in the initial placed memory

A fetch traverses the physical byte map, without consulting an ELF image.
Every successful image read is reproduced in that map at its relocated
address. The converse need not hold across segment boundaries or in the
zero-filled part of a writable mapping.
-/
namespace AbiLean.LiveMap
open DataMemory (Memory Contains)
open DsoLoad (Bytes)
open GnuImage (Image Raw)
open AliasFiles (Host Base Data Primary Supplied)
open RelayFiles (File ImageBounds)
open OwnerFiles (Preload)

def fetch (mem : Memory) : Nat → Nat → Option Bytes
  | _,0 => some []
  | addr,n+1 => do
    let head ← mem addr
    let tail ← fetch mem (addr+1) n
    return head :: tail

def Maps (mem : Memory) (i : Image) (bias : Nat) : Prop :=
  ∀ {addr n bs}, GnuImage.read i addr n = some bs → fetch mem (bias+addr) n = some bs

variable {m m' : Memory} {addr n bias lo : Nat} {bs : Bytes} {i : Image}
  {raw : Raw} {client : Bool} {u : Base} {d t : Data} {h : Host} {f g : File}

theorem fetch_congr (h : ∀ j < n, m (addr+j) = m' (addr+j)) :
    fetch m addr n = fetch m' addr n := by
  induction n generalizing addr with
  | zero => rfl
  | succ n ih =>
    have tail (j : Nat) (lt : j < n) : m (addr+1+j) = m' (addr+1+j) := by
      simpa only [Nat.add_assoc,Nat.add_comm 1 j] using h (j+1) (Nat.succ_lt_succ lt)
    have first : m addr = m' addr := h 0 (Nat.succ_pos n)
    rw [fetch,fetch,first,ih tail]

private theorem contains_cons {head : UInt8} :
    Contains m addr (head :: bs) ↔ m addr = some head ∧ Contains m (addr+1) bs := by
  constructor
  · intro bytes
    refine ⟨by simpa using bytes 0 (Nat.succ_pos _),?_⟩
    intro j lt
    simpa [Nat.add_assoc,Nat.add_comm 1 j] using bytes (j+1) (Nat.succ_lt_succ lt)
  · rintro ⟨first,rest⟩ j lt
    cases j with
    | zero => simpa using first
    | succ j =>
      simpa [Nat.add_assoc,Nat.add_comm 1 j] using rest j (Nat.lt_of_succ_lt_succ lt)

theorem fetch_iff :
    fetch m addr n = some bs ↔ bs.length = n ∧ Contains m addr bs := by
  induction n generalizing addr bs with
  | zero => cases bs <;> simp [fetch,Contains]
  | succ n ih =>
    cases bs <;> simp [fetch,bind,Option.bind_eq_some,pure,contains_cons,ih,and_assoc]
    constructor
    · rintro ⟨_,first,_,len,tail,rfl,rfl⟩
      exact ⟨len,first,tail⟩
    · rintro ⟨len,first,tail⟩
      exact ⟨_,first,_,len,tail,rfl,rfl⟩

theorem Maps.byte (mapped : Maps m i bias) (read : GnuImage.read i addr n = some bs)
    (j : Nat) (lt : j < n) :
    m (bias+addr+j) = bs[j]? := by
  obtain ⟨len,bytes⟩ := fetch_iff.mp (mapped read)
  exact bytes j (by rwa [len])

/-- Restrict a mapped, file-backed read to a new memory that preserves
its byte window. This includes the vacuous window of a zero-length read. -/
theorem Maps.preserve (mapped : Maps m i bias) (read : GnuImage.read i addr n = some bs)
    (same : ∀ j < n, m' (bias+addr+j) = m (bias+addr+j)) :
    fetch m' (bias+addr) n = some bs :=
  (fetch_congr same).trans (mapped read)

theorem of_bytes (ordered : DataImage.Ordered i)
    (copy : ∀ p v, DataImage.byte i p = some v → m (bias+p) = some v) :
    Maps m i bias := by
  intro addr n bs read
  obtain ⟨len,bytes,_⟩ := ordered.bytes read
  refine fetch_iff.mpr ⟨len,?_⟩
  intro j lt
  rw [Nat.add_assoc,List.getElem?_eq_getElem lt]
  exact copy _ _ ((bytes j lt).trans (List.getElem?_eq_getElem lt))

theorem ordinary (profile : GnuImage.Profile raw client i) (bounds : ImageBounds i lo)
    (copy : ∀ p, lo ≤ p → p < lo+8192 → m (bias+p) = DataImage.byte i p) :
    Maps m i bias := by
  apply of_bytes (DataImage.ordinary profile)
  intro p v hit
  obtain ⟨s,loc,_⟩ := Option.bind_eq_some.mp hit
  obtain ⟨mem,hp,_,endPos,_⟩ := (GnuImage.locate_iff profile p 1 s).mp loc
  obtain ⟨start,stop⟩ := bounds s mem
  have size : s.filesz ≤ s.memsz := by
    obtain ⟨_,_,_,_,_,_,⟨_,rx,rw,_⟩,_,loads,_⟩ := profile
    rw [loads] at mem
    simp only [List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl|rfl
    · exact rx.2.2.2.2.1
    · exact rw.2.2.2.2.1
  exact (copy p (Nat.le_trans start hp) (by omega)).trans hit

theorem provider (profile : PageImage.Profile raw i)
    (copy : ∀ p, p < 16384 → m (bias+p) = PageImage.byte i p) : Maps m i bias := by
  apply of_bytes profile.ordered
  intro p v hit
  have byte := profile.file_byte hit
  have inside := profile.bound (fun missing => by rw [byte] at missing; contradiction)
  exact (copy p inside).trans byte

/-- These four images occur in both configurations. -/
structure Family (m : Memory) (u : Base) (d : Data) (b : DataPlacement.Bases) : Prop where
  app : Maps m u.app 0
  left : Maps m u.left b.left
  right : Maps m u.right b.right
  owner : Maps m d.img b.owner

abbrev single (u : Base) (d : Data) (b : DataPlacement.Bases) : Memory :=
  PagePlacement.initial u.app u.left u.right (PageImage.byte d.img) b

private theorem common {b : DataPlacement.Bases} (base : Primary h u)
    (file : Supplied u f d) (placed : PagePlacement.Placed b)
    (same : ∀ p, (0x400000 ≤ p ∧ p < 0x402000) ∨
      (b.left ≤ p ∧ p < b.left+8192) ∨ (b.right ≤ p ∧ p < b.right+8192) ∨
      (b.owner ≤ p ∧ p < b.owner+16384) → m p = single u d b p) :
    Family m u d b := by
  have fixed := base.fixed
  obtain ⟨app,_,_,left,_,_,right,_⟩ := base
  constructor
  · apply ordinary app fixed.appBounds
    intro p lo hi
    rw [Nat.zero_add,same p (.inl ⟨lo,hi⟩),single,PagePlacement.initial,if_pos ⟨lo,hi⟩]
  · apply ordinary left fixed.leftBounds
    intro p _ hi
    have start := placed.1.1.1
    have range : b.left ≤ b.left+p ∧ b.left+p < b.left+8192 := by omega
    rw [same _ (.inr (.inl range)),single,PagePlacement.initial,
      if_neg (by omega),if_pos range,Nat.add_sub_cancel_left]
  · apply ordinary right fixed.rightBounds
    intro p _ hi
    have start := placed.1.2.1.1
    have sep := placed.1.2.2
    have range : b.right ≤ b.right+p ∧ b.right+p < b.right+8192 := by omega
    rw [same _ (.inr (.inr (.inl range))),single,PagePlacement.initial,
      if_neg (by omega),if_neg (by omega),if_pos range,Nat.add_sub_cancel_left]
  · apply provider file.1
    intro p hi
    have start := placed.2.1.1
    obtain ⟨leftSep,rightSep⟩ := placed.2.2.2
    have range : b.owner ≤ b.owner+p ∧ b.owner+p < b.owner+16384 := by omega
    rw [same _ (.inr (.inr (.inr range))),single,PagePlacement.initial,
      if_neg (by omega),if_neg (by omega),if_neg (by omega),if_pos range,Nat.add_sub_cancel_left]

section Single
variable {b : DataPlacement.Bases}

theorem single_maps (base : Primary h u) (file : Supplied u f d)
    (placed : PagePlacement.Placed b) : Family (single u d b) u d b :=
  common base file placed (fun _ _ => rfl)

theorem single_app (base : Primary h u) (file : Supplied u f d)
    (placed : PagePlacement.Placed b) : Maps (single u d b) u.app 0 :=
  (single_maps base file placed).app

theorem single_left (base : Primary h u) (file : Supplied u f d)
    (placed : PagePlacement.Placed b) : Maps (single u d b) u.left b.left :=
  (single_maps base file placed).left

theorem single_right (base : Primary h u) (file : Supplied u f d)
    (placed : PagePlacement.Placed b) : Maps (single u d b) u.right b.right :=
  (single_maps base file placed).right

theorem single_owner (base : Primary h u) (file : Supplied u f d)
    (placed : PagePlacement.Placed b) : Maps (single u d b) d.img b.owner :=
  (single_maps base file placed).owner

end Single

section Dual
open OwnerPlacement (Placed Bases initial)
variable {b : Bases}

theorem dual_maps (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) : Family (initial u d t b) u d b.toBases ∧
      Maps (initial u d t b) t.img b.extra := by
  constructor
  · apply common base file placed.1
    intro p live
    have start := placed.2.1.1
    obtain ⟨left,right,owner⟩ := placed.2.2.2
    rw [initial,if_neg (by omega)]
  · apply provider pre.1.1
    intro p hi
    rw [initial,if_pos (by omega),Nat.add_sub_cancel_left]

theorem dual_app (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) : Maps (initial u d t b) u.app 0 :=
  (dual_maps base file pre placed).1.app

theorem dual_left (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) : Maps (initial u d t b) u.left b.left :=
  (dual_maps base file pre placed).1.left

theorem dual_right (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) : Maps (initial u d t b) u.right b.right :=
  (dual_maps base file pre placed).1.right

theorem dual_owner (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) : Maps (initial u d t b) d.img b.owner :=
  (dual_maps base file pre placed).1.owner

theorem dual_extra (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) : Maps (initial u d t b) t.img b.extra :=
  (dual_maps base file pre placed).2

end Dual
end AbiLean.LiveMap
