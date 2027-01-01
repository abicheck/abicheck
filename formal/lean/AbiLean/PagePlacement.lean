/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataPlacement

/-!
# Physical relocation with a four-page data owner

The pointer slot stays on the third page. The word can be unaligned and
can cross into the fourth. The owner supplies a byte map including any
zero-filled tail. All four patches precede changes to page permissions.
-/
namespace AbiLean.PagePlacement
open DataPlacement (Bases patches)
open DataPlan (Patch Separate applyAll)
open DataMemory (Memory load Apart)
open GnuImage (Image)

def Placed (b : Bases) : Prop :=
  DataCPU.Placed b.left b.right ∧ DsoCall.Bias b.owner ∧ b.owner+16384 ≤ 2^47 ∧
  (b.owner+16384 ≤ b.left ∨ b.left+8192 ≤ b.owner) ∧
  (b.owner+16384 ≤ b.right ∨ b.right+8192 ≤ b.owner)

instance (b) : Decidable (Placed b) := by
  unfold Placed DataCPU.Placed DsoCall.Bias
  infer_instance

theorem possible : ∃ b, Placed b := ⟨⟨0x402000,0x404000,0x406000⟩,by decide⟩

def Valid (l : DataPlacement.Layout) : Prop :=
  0x401000 ≤ l.a ∧ l.a+8 ≤ 0x402000 ∧ l.a%8 = 0 ∧
  0x401000 ≤ l.b ∧ l.b+8 ≤ 0x402000 ∧ l.b%8 = 0 ∧ l.a ≠ l.b ∧
  4096 ≤ l.got ∧ l.got+8 ≤ 8192 ∧ l.got%8 = 0 ∧
  8192 ≤ l.slot ∧ l.slot+8 ≤ 12288 ∧ l.slot%8 = 0 ∧
  8192 ≤ l.addend ∧ l.addend+4 ≤ 16384 ∧
  (l.slot+8 ≤ l.addend ∨ l.addend+4 ≤ l.slot) ∧ l.pcA < 4096 ∧ l.pcB < 4096

def initial (app left right : Image) (owner : Memory) (b : Bases) : Memory := fun addr =>
  if 0x400000 ≤ addr ∧ addr < 0x402000 then DataImage.byte app addr
  else if b.left ≤ addr ∧ addr < b.left+8192 then DataImage.byte left (addr-b.left)
  else if b.right ≤ addr ∧ addr < b.right+8192 then DataImage.byte right (addr-b.right)
  else if b.owner ≤ addr ∧ addr < b.owner+16384 then owner (addr-b.owner)
  else none

variable {app left right : Image} {owner : Memory} {b : Bases} {l : DataPlacement.Layout}
  {ps : List Patch} {p y : Nat}

theorem separated (placed : Placed b) (valid : Valid l) : Separate (patches l b) := by
  obtain ⟨⟨⟨left,_,_⟩,⟨right,_,_⟩,_⟩,⟨owner,_,_⟩,_,apart,_⟩ := placed
  unfold Valid at valid
  simp [Separate,patches,List.pairwise_cons,Apart]
  omega

theorem canonical (placed : Placed b) (valid : Valid l) :
    ∀ q ∈ patches l b, q.addr+8 ≤ 2^47 ∧ q.addr%8 = 0 ∧ q.value < 2^47 := by
  obtain ⟨⟨⟨_,la,ll⟩,⟨_,_,rl⟩,_⟩,⟨_,oa,_⟩,ol,_⟩ := placed
  unfold Valid at valid
  simp [patches]
  omega

theorem slots (placed : Placed b) (valid : Valid l)
    (perm : ps.Perm (patches l b)) (raw : Memory) :
    let mem := applyAll raw ps
    load mem l.a 8 = some (b.left+l.pcA) ∧ load mem l.b 8 = some (b.right+l.pcB) ∧
    load mem (b.left+l.got) 8 = some (b.owner+l.slot) ∧
    load mem (b.owner+l.slot) 8 = some (b.owner+l.addend) := by
  have sep := separated placed valid
  have slot (addr value : Nat) (hit : Patch.mk addr value ∈ patches l b) :
      load (applyAll raw (patches l b)) addr 8 = some value := by
    have limit : value < 2^47 := (canonical placed valid _ hit).2.2
    exact DataPlan.load_slot raw sep hit (show value < 2^64 by omega)
  dsimp only
  rw [← DataPlan.reorder raw sep perm.symm]
  exact ⟨slot _ _ (by simp [patches]),slot _ _ (by simp [patches]),
    slot _ _ (by simp [patches]),slot _ _ (by simp [patches])⟩

theorem operand (placed : Placed b) (valid : Valid l)
    (perm : ps.Perm (patches l b)) (i : Nat) (lt : i < 4) :
    applyAll (initial app left right owner b) ps (b.owner+l.addend+i) =
      owner (l.addend+i) := by
  obtain ⟨_,⟨start,_,_⟩,_,a,c⟩ := placed
  unfold Valid at valid
  have frame : ∀ q ∈ ps, ¬ DataPlan.Covers q (b.owner+l.addend+i) := by
    intro q hit
    have mem := perm.mem_iff.mp hit
    simp only [patches,List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl | rfl | rfl | rfl <;> simp only [DataPlan.Covers] <;> omega
  rw [DataPlan.frame _ frame,initial,if_neg (by omega),if_neg (by omega),if_neg (by omega),
    if_pos (by omega),Nat.add_assoc,Nat.add_sub_cancel_left]

theorem record (placed : Placed b) (valid : Valid l)
    (perm : ps.Perm (patches l b)) (ptr : 0x400000 ≤ p ∧ p+8 ≤ 0x401000)
    (word : load (DataImage.byte app) (p+4) 4 = some y) :
    load (applyAll (initial app left right owner b) ps) (p+4) 4 = some y := by
  obtain ⟨⟨⟨start,_,_⟩,_,_⟩,⟨base,_,_⟩,_⟩ := placed
  unfold Valid at valid
  have frame : ∀ q ∈ ps, Apart (p+4) 4 q.addr 8 := by
    intro q hit
    have mem := perm.mem_iff.mp hit
    simp only [patches,List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl | rfl | rfl | rfl <;> simp only [Apart] <;> omega
  rw [DataPlan.load_frame _ frame,← word]
  apply DataMemory.load_same
  intro i lt
  rw [initial,if_pos (by omega)]

/-- A prefix of the installation cannot change an instruction byte. -/
theorem code (placed : Placed b) (valid : Valid l)
    (subset : ∀ q ∈ ps, q ∈ patches l b) (raw : Memory)
    (inCode : (0x400000 ≤ p ∧ p < 0x401000) ∨
      (b.left ≤ p ∧ p < b.left+4096) ∨ (b.right ≤ p ∧ p < b.right+4096)) :
    applyAll raw ps p = raw p := by
  obtain ⟨⟨⟨start,_,_⟩,⟨start',_,_⟩,sep⟩,⟨base,_,_⟩,_,a,c⟩ := placed
  unfold Valid at valid
  apply DataPlan.frame
  intro q hit
  have mem := subset q hit
  simp only [patches,List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl | rfl | rfl <;> simp only [DataPlan.Covers] <;> omega

end AbiLean.PagePlacement
