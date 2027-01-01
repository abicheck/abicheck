/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataCPU
import AbiLean.DataImage
import AbiLean.DataPlan

/-!
# Four relocations and two data reads in one physical memory

The application and function DSOs reserve two pages each. The data DSO
reserves three. Every patch writes eight little-endian bytes. The words
loaded into RAX and EAX come from that same byte map.
-/
namespace AbiLean.DataPlacement
open GnuImage (Image)
open DataImage (byte)
open DataMemory (Memory load Apart)
open DataPlan (Patch Separate applyAll)

structure Bases where
  left : Nat
  right : Nat
  owner : Nat
  deriving Repr, DecidableEq

def Placed (b : Bases) : Prop :=
  DataCPU.Placed b.left b.right ∧ DsoCall.Bias b.owner ∧ b.owner + 12288 ≤ 2^47 ∧
  (b.owner + 12288 ≤ b.left ∨ b.left + 8192 ≤ b.owner) ∧
  (b.owner + 12288 ≤ b.right ∨ b.right + 8192 ≤ b.owner)

instance (b) : Decidable (Placed b) := by
  unfold Placed DataCPU.Placed DsoCall.Bias
  infer_instance

structure Layout where
  a : Nat
  b : Nat
  got : Nat
  slot : Nat
  addend : Nat
  pcA : Nat
  pcB : Nat
  deriving Repr, DecidableEq

def Valid (l : Layout) : Prop :=
  0x401000 ≤ l.a ∧ l.a + 8 ≤ 0x402000 ∧ l.a % 8 = 0 ∧
  0x401000 ≤ l.b ∧ l.b + 8 ≤ 0x402000 ∧ l.b % 8 = 0 ∧ l.a ≠ l.b ∧
  4096 ≤ l.got ∧ l.got + 8 ≤ 8192 ∧ l.got % 8 = 0 ∧
  8192 ≤ l.slot ∧ l.slot + 8 ≤ 12288 ∧ l.slot % 8 = 0 ∧
  8192 ≤ l.addend ∧ l.addend + 4 ≤ 12288 ∧ l.addend % 4 = 0 ∧
  (l.slot + 8 ≤ l.addend ∨ l.addend + 4 ≤ l.slot) ∧
  l.pcA < 4096 ∧ l.pcB < 4096

instance (l) : Decidable (Valid l) := by unfold Valid; infer_instance

def initial (app left right owner : Image) (b : Bases) : Memory := fun addr =>
  if 0x400000 ≤ addr ∧ addr < 0x402000 then byte app addr
  else if b.left ≤ addr ∧ addr < b.left + 8192 then byte left (addr-b.left)
  else if b.right ≤ addr ∧ addr < b.right + 8192 then byte right (addr-b.right)
  else if b.owner ≤ addr ∧ addr < b.owner + 12288 then byte owner (addr-b.owner)
  else none

variable {app left right owner : Image} {b : Bases} {l : Layout} {p x y : Nat}

theorem initial_app (lo : 0x400000 ≤ p) (hi : p < 0x402000) :
    initial app left right owner b p = byte app p := if_pos ⟨lo,hi⟩

theorem initial_left (placed : Placed b) (hi : p < 8192) :
    initial app left right owner b (b.left+p) = byte left p := by
  have start := placed.1.1.1
  rw [initial,if_neg (by omega),if_pos (by omega),Nat.add_sub_cancel_left]

theorem initial_right (placed : Placed b) (hi : p < 8192) :
    initial app left right owner b (b.right+p) = byte right p := by
  have start := placed.1.2.1.1
  have sep := placed.1.2.2
  rw [initial,if_neg (by omega),if_neg (by omega),if_pos (by omega),Nat.add_sub_cancel_left]

theorem initial_owner (placed : Placed b) (hi : p < 12288) :
    initial app left right owner b (b.owner+p) = byte owner p := by
  have start := placed.2.1.1
  obtain ⟨a,c⟩ := placed.2.2.2
  rw [initial,if_neg (by omega),if_neg (by omega),if_neg (by omega),
    if_pos (by omega),Nat.add_sub_cancel_left]

private theorem load_at {mem src : Memory} {q n : Nat}
    (same : ∀ k < n, mem (p+k) = src (q+k)) : load mem p n = load src q n := by
  induction n generalizing p q with
  | zero => rfl
  | succ n ih =>
    have head : mem p = src q := same 0 (Nat.succ_pos _)
    have tail : load mem (p+1) n = load src (q+1) n := by
      apply ih
      intro k lt
      simpa [Nat.add_assoc,Nat.add_comm 1 k] using same (k+1) (Nat.succ_lt_succ lt)
    rw [load,load,head,tail]

/-- The owner's RELATIVE, the reader's GLOB_DAT and the caller's two
JUMP_SLOT relocations. Values and destinations are absolute addresses. -/
def patches (l : Layout) (b : Bases) : List Patch :=
  [⟨b.owner+l.slot,b.owner+l.addend⟩,
   ⟨b.left+l.got,b.owner+l.slot⟩,
   ⟨l.a,b.left+l.pcA⟩,
   ⟨l.b,b.right+l.pcB⟩]

theorem separated (placed : Placed b) (valid : Valid l) : Separate (patches l b) := by
  obtain ⟨⟨⟨left,_,_⟩,_⟩,⟨owner,_,_⟩,_,apart,_⟩ := placed
  unfold Valid at valid
  simp [Separate,patches,List.pairwise_cons,Apart]
  omega

theorem canonical (placed : Placed b) (valid : Valid l) :
    ∀ q ∈ patches l b, q.addr + 8 ≤ 2^47 ∧ q.addr % 8 = 0 ∧ q.value < 2^47 := by
  obtain ⟨⟨⟨_,la,ll⟩,⟨_,_,rl⟩,_⟩,⟨_,oa,_⟩,ol,_⟩ := placed
  unfold Valid at valid
  simp [patches]
  omega

theorem data_apart (placed : Placed b) (valid : Valid l) :
    ∀ q ∈ patches l b, Apart (b.owner+l.addend) 4 q.addr 8 := by
  obtain ⟨_,⟨owner,_,_⟩,_,apart,_⟩ := placed
  unfold Valid at valid
  simp [patches,Apart]
  omega

theorem app_apart (placed : Placed b) (valid : Valid l) {n : Nat}
    (bound : p+n ≤ 0x401000) : ∀ q ∈ patches l b, Apart p n q.addr 8 := by
  obtain ⟨⟨⟨left,_,_⟩,_⟩,⟨owner,_,_⟩,_⟩ := placed
  unfold Valid at valid
  simp [patches,Apart]
  omega

variable {ps : List Patch}

theorem reads (placed : Placed b) (valid : Valid l)
    (perm : ps.Perm (patches l b))
    (xo : load (byte owner) l.addend 4 = some x)
    (ya : load (byte app) (p+4) 4 = some y)
    (ptr : 0x400000 ≤ p ∧ p+8 ≤ 0x401000) :
    let mem := applyAll (initial app left right owner b) ps
    load mem l.a 8 = some (b.left+l.pcA) ∧
    load mem l.b 8 = some (b.right+l.pcB) ∧
    load mem (b.left+l.got) 8 = some (b.owner+l.slot) ∧
    load mem (b.owner+l.slot) 8 = some (b.owner+l.addend) ∧
    load mem (b.owner+l.addend) 4 = some x ∧ load mem (p+4) 4 = some y := by
  let raw := initial app left right owner b
  have sep := separated placed valid
  have slot (addr value : Nat) (hit : Patch.mk addr value ∈ patches l b) :
      load (applyAll raw (patches l b)) addr 8 = some value := by
    have limit : value < 2^47 := (canonical placed valid _ hit).2.2
    exact DataPlan.load_slot raw sep hit (show value < 2^64 by omega)
  dsimp only
  rw [← DataPlan.reorder raw sep perm.symm]
  refine ⟨slot _ _ (by simp [patches]),slot _ _ (by simp [patches]),
    slot _ _ (by simp [patches]),slot _ _ (by simp [patches]),?_,?_⟩
  · rw [DataPlan.load_frame raw (data_apart placed valid),← xo]
    apply load_at
    intro k lt
    rw [Nat.add_assoc]
    exact initial_owner placed (by unfold Valid at valid; omega)
  · rw [DataPlan.load_frame raw (app_apart placed valid (p := p+4) (n := 4) (by omega)),← ya]
    exact load_at fun k lt => initial_app (by omega) (by omega)

/-- No byte of any instruction page can be changed by these writes.
This also applies before the plan has finished. -/
theorem code_frame (placed : Placed b) (valid : Valid l)
    (subset : ∀ q ∈ ps, q ∈ patches l b) (mem : Memory)
    (code : (0x400000 ≤ p ∧ p < 0x401000) ∨
      (b.left ≤ p ∧ p < b.left + 4096) ∨ (b.right ≤ p ∧ p < b.right + 4096)) :
    applyAll mem ps p = mem p := by
  apply DataPlan.frame
  intro q hit
  have patch := subset q hit
  obtain ⟨⟨⟨left,_,_⟩,⟨right,_,_⟩,lr⟩,⟨owner,_,_⟩,_,ol,orr⟩ := placed
  obtain ⟨a,a',_,c,c',_,_,got,got',_,slot,slot',_⟩ := valid
  simp only [patches,List.mem_cons,List.not_mem_nil,or_false] at patch
  rcases patch with rfl | rfl | rfl | rfl <;> simp only [DataPlan.Covers]
  · clear lr
    rcases code with h | h | h
    · clear ol orr; omega
    · clear orr; omega
    · clear ol; omega
  · clear ol orr
    omega
  · clear lr ol orr
    omega
  · clear lr ol orr
    omega

end AbiLean.DataPlacement
