/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasLink
import AbiLean.PagePlacement
import AbiLean.DataRun

/-! From the eager lookup plan and both raw RELA entries to six
disjoint writes. The two read windows can coincide or overlap. -/
namespace AbiLean.AliasPlacement
open AliasFiles AliasLink
open DataPlacement (Bases)
open PagePlacement (Placed initial)
open DataMemory (load Memory Apart)
open DataPlan (Patch Separate applyAll)
open RelayFiles (File)
open ElfLoad (word)

def bias (u : Base) (b : Bases) : NeededBinding.Biases := fun x =>
  if x = u.first then b.left else if x = u.second then b.right else b.owner

def relocate (u : Base) (b : Bases) (w : RelayPatch.Write) : Patch :=
  ⟨RelayAddress.physical (bias u b) w.slot,NeededBinding.address (bias u b) w.target⟩

def Install (u : Base) (d : Data) (b : Bases) (ps : List Patch) : Prop :=
  let w := world u (some d)
  Bound u d ∧ ∃ ws rel, RelayPatch.Plan w.targets (w.requests (schedule u)) ws ∧
    GnuImage.read d.img (GnuTables.tag d.img 7) 48 = some rel ∧
    word rel 8 8 = 8 ∧ word rel 32 8 = 8 ∧
    ps.Perm (DataRun.relative b rel :: ⟨b.owner+word rel 24 8,b.owner+word rel 40 8⟩ ::
      ws.map (relocate u b))

def patches (u : Base) (d : Data) (b : Bases) : List Patch :=
  [⟨b.owner+8192,b.owner+d.p⟩,⟨b.owner+8200,b.owner+d.q⟩,
    ⟨b.right+u.b.request.got,b.owner+8200⟩,⟨b.left+u.a.request.got,b.owner+8192⟩,
    ⟨u.frame.left.got,b.left+u.symA.value⟩,⟨u.frame.right.got,b.right+u.symB.value⟩]

def memory (u : Base) (d : Data) (b : Bases) (ps : List Patch) :=
  applyAll (initial u.app u.left u.right (PageImage.byte d.img) b) ps

variable {u : Base} {d : Data} {h : Host} {f : File} {b : Bases} {ps : List Patch}

theorem install_iff (base : Primary h u) (file : Supplied u f d) :
    Install u d b ps ↔ Bound u d ∧ ps.Perm (patches u d b) := by
  obtain ⟨rel,read,sa,ra,pa,sb,rb,pb⟩ := file.relative
  have fixed := base.fixed
  have actual : DataRun.relative b rel :: ⟨b.owner+word rel 24 8,b.owner+word rel 40 8⟩ ::
      (writes u d).map (relocate u b) = patches u d b := by
    simp [DataRun.relative,writes,prior,relocate,bias,RelayAddress.physical,RelayAddress.base,
      RelayPatch.Write.slot,RelayPatch.Request.slot,NeededBinding.address,fixed.ca,fixed.cb,
      Ne.symm fixed.ab,patches,file.slots.1,file.slots.2,sa,pa,sb,pb]
  constructor
  · rintro ⟨ok,ws,r,winners,hit,_,_,perm⟩
    have eq := (RelayPatch.success_iff.mpr winners).symm.trans
      (RelayPatch.success_iff.mpr (plan base file ok))
    cases (Prod.mk.inj eq).1
    cases Option.some.inj (hit.symm.trans read)
    exact ⟨ok,actual ▸ perm⟩
  · rintro ⟨ok,perm⟩
    exact ⟨ok,_,_,plan base file ok,read,ra,rb,actual.symm ▸ perm⟩

def Valid (u : Base) (d : Data) : Prop :=
  0x401000 ≤ u.frame.left.got ∧ u.frame.left.got+8 ≤ 0x402000 ∧ u.frame.left.got%8 = 0 ∧
  0x401000 ≤ u.frame.right.got ∧ u.frame.right.got+8 ≤ 0x402000 ∧ u.frame.right.got%8 = 0 ∧
  u.frame.left.got ≠ u.frame.right.got ∧
  4096 ≤ u.a.request.got ∧ u.a.request.got+8 ≤ 8192 ∧ u.a.request.got%8 = 0 ∧
  4096 ≤ u.b.request.got ∧ u.b.request.got+8 ≤ 8192 ∧ u.b.request.got%8 = 0 ∧
  u.symA.value < 4096 ∧ u.symB.value < 4096 ∧
  8208 ≤ d.p ∧ d.p+4 ≤ 16384 ∧ 8208 ≤ d.q ∧ d.q+4 ≤ 16384

theorem valid (base : Primary h u) (file : Supplied u f d) : Valid u d := by
  obtain ⟨_,_,⟨_,caller⟩,_,a,_,_,c,_,fixed⟩ := base
  obtain ⟨⟨_,_,_,_,_,_,lo,hi,al⟩,⟨_,_,_,_,_,_,lo',hi',al'⟩,_,_,_,_,_,_,ne,_⟩ := caller
  obtain ⟨g,g',ga,_⟩ := a.got_bounds
  obtain ⟨r,r',ra,_⟩ := c.got_bounds
  obtain ⟨sa,ea,_⟩ := fixed.first
  obtain ⟨sb,eb,_⟩ := fixed.second
  exact ⟨lo,hi,al,lo',hi',al',ne,g,g',ga,r,r',ra,by omega,by omega,file.bounds⟩

theorem separated (placed : Placed b) (ok : Valid u d) : Separate (patches u d b) := by
  obtain ⟨⟨⟨left,_,_⟩,⟨right,_,_⟩,sep⟩,⟨owner,_,_⟩,_,apart,_⟩ := placed
  unfold Valid at ok
  simp [Separate,patches,List.pairwise_cons,Apart]
  omega

theorem canonical (placed : Placed b) (ok : Valid u d) :
    ∀ q ∈ patches u d b, q.addr+8 ≤ 2^47 ∧ q.addr%8 = 0 ∧ q.value < 2^47 := by
  obtain ⟨⟨⟨_,la,ll⟩,⟨_,ra,rl⟩,_⟩,⟨_,oa,_⟩,ol,_⟩ := placed
  unfold Valid at ok
  simp [patches]
  omega

theorem slots (placed : Placed b) (ok : Valid u d) (perm : ps.Perm (patches u d b)) :
    let mem := memory u d b ps
    load mem u.frame.left.got 8 = some (b.left+u.symA.value) ∧
    load mem u.frame.right.got 8 = some (b.right+u.symB.value) ∧
    load mem (b.left+u.a.request.got) 8 = some (b.owner+8192) ∧
    load mem (b.right+u.b.request.got) 8 = some (b.owner+8200) ∧
    load mem (b.owner+8192) 8 = some (b.owner+d.p) ∧
    load mem (b.owner+8200) 8 = some (b.owner+d.q) := by
  have sep := separated placed ok
  have slot (addr value : Nat) (hit : Patch.mk addr value ∈ patches u d b) :
      load (memory u d b (patches u d b)) addr 8 = some value := by
    have limit : value < 2^47 := (canonical placed ok _ hit).2.2
    exact DataPlan.load_slot _ sep hit (show value < 2^64 by omega)
  dsimp only [memory]
  rw [← DataPlan.reorder _ sep perm.symm]
  exact ⟨slot _ _ (by simp [patches]),slot _ _ (by simp [patches]),
    slot _ _ (by simp [patches]),slot _ _ (by simp [patches]),
    slot _ _ (by simp [patches]),slot _ _ (by simp [patches])⟩

theorem operand (placed : Placed b) (ok : Valid u d) (perm : ps.Perm (patches u d b))
    {p : Nat} (lo : 8208 ≤ p) (hi : p+4 ≤ 16384) (i : Nat) (lt : i < 4) :
    memory u d b ps (b.owner+p+i) = PageImage.byte d.img (p+i) := by
  obtain ⟨_,⟨start,_,_⟩,_,a,c⟩ := placed
  unfold Valid at ok
  have frame : ∀ x ∈ ps, ¬ DataPlan.Covers x (b.owner+p+i) := by
    intro x hit
    have mem := perm.mem_iff.mp hit
    simp only [patches,List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl | rfl | rfl | rfl | rfl | rfl <;> simp only [DataPlan.Covers] <;> omega
  rw [memory,DataPlan.frame _ frame,initial,if_neg (by omega),if_neg (by omega),if_neg (by omega),
    if_pos (by omega),Nat.add_assoc,Nat.add_sub_cancel_left]

/-- Even a partial sequence of these writes preserves all three code pages. -/
theorem code (placed : Placed b) (ok : Valid u d)
    (subset : ∀ q ∈ ps, q ∈ patches u d b) (raw : Memory) {p : Nat}
    (inCode : (0x400000 ≤ p ∧ p < 0x401000) ∨
      (b.left ≤ p ∧ p < b.left+4096) ∨ (b.right ≤ p ∧ p < b.right+4096)) :
    applyAll raw ps p = raw p := by
  obtain ⟨⟨⟨start,_,_⟩,⟨start',_,_⟩,sep⟩,⟨owner,_,_⟩,_,a,c⟩ := placed
  unfold Valid at ok
  apply DataPlan.frame
  intro q hit
  have mem := subset q hit
  simp only [patches,List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl | rfl | rfl | rfl | rfl <;> simp only [DataPlan.Covers] <;> omega

end AbiLean.AliasPlacement
