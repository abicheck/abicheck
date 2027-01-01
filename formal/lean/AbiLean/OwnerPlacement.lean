/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasPlacement

/-!
# Relocating two readers and two data providers

Each data image installs both of its own pointers. Only the two GLOB_DAT
values depend on which provider wins each lookup. The two reader operands
can alias in one image or select disjoint regions in different images.
-/
namespace AbiLean.OwnerPlacement
open AliasFiles
open AliasPlacement (Valid)
open DataMemory (load Memory Apart)
open DataPlan (Patch Separate applyAll)

structure Bases extends DataPlacement.Bases where
  extra : Nat
  deriving Repr, DecidableEq

def Placed (b : Bases) : Prop :=
  PagePlacement.Placed b.toBases ∧ DsoCall.Bias b.extra ∧ b.extra+16384 ≤ 2^47 ∧
  (b.extra+16384 ≤ b.left ∨ b.left+8192 ≤ b.extra) ∧
  (b.extra+16384 ≤ b.right ∨ b.right+8192 ≤ b.extra) ∧
  (b.extra+16384 ≤ b.owner ∨ b.owner+16384 ≤ b.extra)

instance (b : Bases) : Decidable (Placed b) := by
  unfold Placed DsoCall.Bias
  infer_instance

theorem possible : ∃ b, Placed b :=
  ⟨⟨⟨0x402000,0x404000,0x406000⟩,0x40a000⟩,by decide⟩

/-- A true selection bit chooses the preloaded image. -/
def origin (b : Bases) (s : Bool) := if s then b.extra else b.owner

def pick (d t : Data) (s : Bool) := if s then t else d

def patches (u : Base) (d t : Data) (a z : Bool) (b : Bases) : List Patch :=
  [⟨b.owner+8192,b.owner+d.p⟩,⟨b.owner+8200,b.owner+d.q⟩,
    ⟨b.extra+8192,b.extra+t.p⟩,⟨b.extra+8200,b.extra+t.q⟩,
    ⟨b.right+u.b.request.got,origin b z+8200⟩,⟨b.left+u.a.request.got,origin b a+8192⟩,
    ⟨u.frame.left.got,b.left+u.symA.value⟩,⟨u.frame.right.got,b.right+u.symB.value⟩]

def initial (u : Base) (d t : Data) (b : Bases) : Memory := fun addr =>
  if b.extra ≤ addr ∧ addr < b.extra+16384 then PageImage.byte t.img (addr-b.extra)
  else PagePlacement.initial u.app u.left u.right (PageImage.byte d.img) b.toBases addr

/-- The choices affect the patch list. Both images are mapped in every case. -/
def memory (u : Base) (d t : Data) (_a _z : Bool) (b : Bases) (ps : List Patch) :=
  applyAll (initial u d t b) ps

variable {u : Base} {d t : Data} {b : Bases} {a z : Bool} {ps : List Patch}

theorem Placed.at_owner (placed : Placed b) (s : Bool) :
    PagePlacement.Placed ⟨b.left,b.right,origin b s⟩ := by
  obtain ⟨p,e,limit,left,right,_⟩ := placed
  cases s
  · exact p
  · exact ⟨p.1,e,limit,left,right⟩

theorem Placed.apart (placed : Placed b) {s r : Bool} (ne : s ≠ r) :
    Apart (origin b s) 16384 (origin b r) 16384 := by
  have sep := placed.2.2.2.2.2
  cases s <;> cases r
  · exact (ne rfl).elim
  · exact sep.symm
  · exact sep
  · exact (ne rfl).elim

theorem valid_pick (vd : Valid u d) (vt : Valid u t) (s : Bool) :
    Valid u (pick d t s) := by
  cases s
  · exact vd
  · exact vt

theorem separated (placed : Placed b) (vd : Valid u d) (_vt : Valid u t) :
    Separate (patches u d t a z b) := by
  obtain ⟨⟨⟨⟨left,_,_⟩,⟨right,_,_⟩,sep⟩,⟨owner,_,_⟩,_,dl,dr⟩,⟨extra,_,_⟩,_,tl,tr,dt⟩ := placed
  unfold Valid at vd
  simp [Separate,patches,List.pairwise_cons,Apart]
  omega

theorem canonical (placed : Placed b) (vd : Valid u d) (vt : Valid u t) :
    ∀ q ∈ patches u d t a z b, q.addr+8 ≤ 2^47 ∧ q.addr%8 = 0 ∧ q.value < 2^47 := by
  have limit (s : Bool) : origin b s+16384 ≤ 2^47 := (placed.at_owner s).2.2.1
  have al := limit a
  have zl := limit z
  obtain ⟨⟨⟨⟨_,la,ll⟩,⟨_,ra,rl⟩,_⟩,⟨_,oa,_⟩,ol,_⟩,⟨_,ea,_⟩,el,_⟩ := placed
  unfold Valid at vd vt
  simp [patches]
  omega

theorem slots (placed : Placed b) (vd : Valid u d) (vt : Valid u t)
    (perm : ps.Perm (patches u d t a z b)) :
    let mem := memory u d t a z b ps
    load mem u.frame.left.got 8 = some (b.left+u.symA.value) ∧
    load mem u.frame.right.got 8 = some (b.right+u.symB.value) ∧
    load mem (b.left+u.a.request.got) 8 = some (origin b a+8192) ∧
    load mem (b.right+u.b.request.got) 8 = some (origin b z+8200) ∧
    load mem (b.owner+8192) 8 = some (b.owner+d.p) ∧
    load mem (b.owner+8200) 8 = some (b.owner+d.q) ∧
    load mem (b.extra+8192) 8 = some (b.extra+t.p) ∧
    load mem (b.extra+8200) 8 = some (b.extra+t.q) := by
  have sep := separated (a := a) (z := z) placed vd vt
  have slot (addr value : Nat) (hit : Patch.mk addr value ∈ patches u d t a z b) :
      load (memory u d t a z b (patches u d t a z b)) addr 8 = some value := by
    have limit : value < 2^47 := (canonical placed vd vt _ hit).2.2
    exact DataPlan.load_slot _ sep hit (show value < 2^64 by omega)
  dsimp only [memory]
  rw [← DataPlan.reorder _ sep perm.symm]
  exact ⟨slot _ _ (by simp [patches]),slot _ _ (by simp [patches]),
    slot _ _ (by simp [patches]),slot _ _ (by simp [patches]),
    slot _ _ (by simp [patches]),slot _ _ (by simp [patches]),
    slot _ _ (by simp [patches]),slot _ _ (by simp [patches])⟩

/-- The selected slots supply the actual two pointer loads reached by the readers. -/
theorem selected (placed : Placed b) (vd : Valid u d) (vt : Valid u t)
    (perm : ps.Perm (patches u d t a z b)) :
    let mem := memory u d t a z b ps
    load mem u.frame.left.got 8 = some (b.left+u.symA.value) ∧
    load mem u.frame.right.got 8 = some (b.right+u.symB.value) ∧
    load mem (b.left+u.a.request.got) 8 = some (origin b a+8192) ∧
    load mem (b.right+u.b.request.got) 8 = some (origin b z+8200) ∧
    load mem (origin b a+8192) 8 = some (origin b a+(pick d t a).p) ∧
    load mem (origin b z+8200) 8 = some (origin b z+(pick d t z).q) := by
  obtain ⟨l,r,g,h,dp,dq,tp,tq⟩ := slots placed vd vt perm
  refine ⟨l,r,g,h,?_,?_⟩
  · cases a
    · exact dp
    · exact tp
  · cases z
    · exact dq
    · exact tq

theorem operand (placed : Placed b) (vd : Valid u d) (_vt : Valid u t)
    (perm : ps.Perm (patches u d t a z b)) (s : Bool)
    {p : Nat} (lo : 8208 ≤ p) (hi : p+4 ≤ 16384) (i : Nat) (lt : i < 4) :
    memory u d t a z b ps (origin b s+p+i) = PageImage.byte (pick d t s).img (p+i) := by
  obtain ⟨⟨_,⟨owner,_,_⟩,_,dl,dr⟩,⟨extra,_,_⟩,_,tl,tr,dt⟩ := placed
  unfold Valid at vd
  have frame : ∀ x ∈ ps, ¬ DataPlan.Covers x (origin b s+p+i) := by
    intro x hit
    have mem := perm.mem_iff.mp hit
    simp only [patches,List.mem_cons,List.not_mem_nil,or_false] at mem
    have pos : origin b s = b.owner ∨ origin b s = b.extra := by cases s <;> simp [origin]
    rcases mem with rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl <;>
      simp only [DataPlan.Covers] <;> omega
  rw [memory,DataPlan.frame _ frame]
  cases s
  · simp only [origin,pick,Bool.false_eq_true,if_false]
    rw [initial,if_neg (by omega),PagePlacement.initial,if_neg (by omega),if_neg (by omega),
      if_neg (by omega),if_pos (by omega),Nat.add_assoc,Nat.add_sub_cancel_left]
  · simp only [origin,pick,if_true]
    rw [initial,if_pos (by omega),Nat.add_assoc,Nat.add_sub_cancel_left]

/-- The entire code footprint is unchanged even by a partial patch sequence. -/
theorem code (placed : Placed b) (vd : Valid u d) (_vt : Valid u t)
    (subset : ∀ q ∈ ps, q ∈ patches u d t a z b) (raw : Memory) {p : Nat}
    (inCode : (0x400000 ≤ p ∧ p < 0x401000) ∨
      (b.left ≤ p ∧ p < b.left+4096) ∨ (b.right ≤ p ∧ p < b.right+4096)) :
    applyAll raw ps p = raw p := by
  obtain ⟨⟨⟨⟨left,_,_⟩,⟨right,_,_⟩,sep⟩,⟨owner,_,_⟩,_,dl,dr⟩,⟨extra,_,_⟩,_,tl,tr,_⟩ := placed
  unfold Valid at vd
  apply DataPlan.frame
  intro q hit
  have mem := subset q hit
  simp only [patches,List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl <;>
    simp only [DataPlan.Covers] <;> omega

end AbiLean.OwnerPlacement
