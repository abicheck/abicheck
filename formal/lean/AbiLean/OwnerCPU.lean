/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerFiles
import AbiLean.OwnerPlacement
import AbiLean.AliasCPU
import AbiLean.PageExecution

/-!
# Executing both PIC readers with two relocated data providers

The placed images share one byte map. Both data objects have the same
two page states. A mode change can therefore block the first pointer
load or the first operand reaching the last page of its own provider.
The selected bases enter the projected fault coordinates. The machine
itself obtains its targets from the actual relocated memory.
-/
namespace AbiLean.OwnerCPU
open AliasFiles (Base Data Host Primary Supplied)
open AliasModel (Event)
open AliasCPU (start)
open AliasPlacement (Valid)
open OwnerFiles (Preload Words)
open OwnerPlacement
open PageExecution (checked)
open PageModel (Mode)
open PageRead (Denial Policy Allowed First)
open DataPlan (Patch)
open RelayFiles (File)

def policy (m : Mode) (b : Bases) : Policy := fun addr =>
  if b.extra ≤ addr ∧ addr < b.extra+16384 then PageModel.policy m b.extra addr
  else PageModel.policy m b.owner addr

def absolute (u : Base) (a z : Bool) (b : Bases) : Event → Event
  | .first off addr k r => .first (b.left+(u.symA.value+off)) (origin b a+addr) k r
  | .second x off addr k r => .second x (b.right+(u.symB.value+off)) (origin b z+addr) k r
  | e => e

def words (u : Base) (d t : Data) (a z : Bool) (m : Mode) (b : Bases) (ps : List Patch) :=
  checked (memory u d t a z b ps) (policy m b) 8

def cpu (u : Base) (d t : Data) (a z : Bool) (m : Mode) (b : Bases) (ps : List Patch) :=
  DataCPU.body u.left u.right b.left b.right (words u d t a z m b ps)
    (checked (memory u d t a z b ps) (policy m b) 4)

def Observed (u : Base) (d t : Data) (a z : Bool) (m : Mode) (b : Bases)
    (ps : List Patch) (e : Event) :=
  ∃ di ax r12, AliasCPU.At u.app u.left u.right b.left b.right
    (words u d t a z m b ps) (cpu u d t a z m b ps) (policy m b)
    (start u.app di ax r12) (absolute u a z b e)

def Diverges (u : Base) (d t : Data) (a z : Bool) (m : Mode) (b : Bases)
    (ps : List Patch) :=
  ∃ di ax r12, ∀ n, ∃ r, RelayCPU.run u.app (words u d t a z m b ps)
    (cpu u d t a z m b ps) n (start u.app di ax r12) = some (.live r)

variable {u : Base} {d t : Data} {h : Host} {f g : File} {a z : Bool} {b : Bases}
  {m : Mode} {ps : List Patch} {e e' : Event} {π : Policy} {mem : DataMemory.Memory}
  {x y v w addr n k : Nat} {r : Denial}

theorem absolute_inj (u : Base) (a z : Bool) (b : Bases) :
    absolute u a z b e = absolute u a z b e' ↔ e = e' := by
  cases e <;> cases e' <;> simp [absolute]

theorem local_policy (placed : Placed b) (m : Mode) (s : Bool) (hi : addr < 16384) :
    policy m b (origin b s+addr) = PageModel.policy m 0 addr := by
  have sep := placed.2.2.2.2.2
  cases s
  · change policy m b (b.owner+addr) = _
    rw [policy,if_neg (by omega),PageExecution.bias]
  · change policy m b (b.extra+addr) = _
    rw [policy,if_pos (by omega),PageExecution.bias]

theorem transport (placed : Placed b) (vd : Valid u d) (vt : Valid u t)
    (perm : ps.Perm (patches u d t a z b)) (s : Bool) (lo : 8208 ≤ addr)
    (hi : addr+4 ≤ 16384) (m : Mode) :
    PageRead.read (memory u d t a z b ps) (policy m b) (origin b s+addr) 4 =
      PageRead.read (PageImage.byte (pick d t s).img) (PageModel.policy m 0) addr 4 := by
  apply PageRead.transport
  · exact operand placed vd vt perm s lo hi
  · intro i lt
    rw [Nat.add_assoc,local_policy placed m s (by omega)]

private theorem clear (apart : ∀ s, addr+n ≤ origin b s+8192 ∨ origin b s+16384 ≤ addr) :
    Allowed (policy m b) addr n := by
  intro i lt
  have free (s : Bool) : PageModel.policy m (origin b s) (addr+i) = none := by
    have sep := apart s
    rw [PageModel.policy,if_neg (by omega),if_neg (by omega)]
  unfold policy
  split
  · exact free true
  · exact free false

private theorem app (placed : Placed b) (hi : addr+8 ≤ 0x402000) :
    Allowed (policy m b) addr 8 := by
  apply clear
  intro s
  have lo : 0x402000 ≤ origin b s := (placed.at_owner s).2.1.1
  omega

private theorem left (placed : Placed b) (hi : addr+8 ≤ 8192) :
    Allowed (policy m b) (b.left+addr) 8 := by
  apply clear
  intro s
  have sep : origin b s+16384 ≤ b.left ∨ b.left+8192 ≤ origin b s :=
    (placed.at_owner s).2.2.2.1
  omega

private theorem right (placed : Placed b) (hi : addr+8 ≤ 8192) :
    Allowed (policy m b) (b.right+addr) 8 := by
  apply clear
  intro s
  have sep : origin b s+16384 ≤ b.right ∨ b.right+8192 ≤ origin b s :=
    (placed.at_owner s).2.2.2.2
  omega

private theorem hit (allow : Allowed π addr n) (load : DataMemory.load mem addr n = some x) :
    checked mem π n addr = some x := by
  simp only [checked,PageRead.value_iff.mpr ⟨allow,load⟩]

private theorem fault (miss : PageRead.read mem π addr n = some (.fault k r)) :
    checked mem π n addr = none := by simp only [checked,miss]

private theorem pointer (placed : Placed b) (m : Mode) (s : Bool)
    (lo : 8192 ≤ addr) (hi : addr < 12288) :
    policy m b (origin b s+addr) = m.slot := by
  rw [local_policy placed m s (by omega),PageModel.policy,if_pos (by omega)]

private theorem readable (placed : Placed b) (s : Bool) (lo : 8192 ≤ addr)
    (hi : addr+8 ≤ 12288) (opened : m.slot = none) :
    Allowed (policy m b) (origin b s+addr) 8 := by
  intro i lt
  rw [Nat.add_assoc,pointer placed m s (by omega) (by omega),opened]

private theorem value {d : Data} {p : Nat} (lo : 8208 ≤ addr)
    (read : DataMemory.load (PageImage.byte d.img) addr 4 = some x)
    (eq : PageRead.read mem π p 4 =
      PageRead.read (PageImage.byte d.img) (PageModel.policy m 0) addr 4)
    (opened : m.slot = none) (safe : m.data = none ∨ addr+4 ≤ 12288) :
    checked mem π 4 p = some x := by
  have good : Allowed (PageModel.policy m 0) addr 4 := by
    intro i lt
    rcases safe with all|fit
    · simp [PageModel.policy,opened,all]
    · rw [PageModel.policy,if_pos (by omega),opened]
  simp only [checked,eq,PageRead.value_iff.mpr ⟨good,read⟩]

private theorem denied {d : Data} {p : Nat} (lo : 8208 ≤ addr) (hi : addr+4 ≤ 16384)
    (mapped : ∀ i < 4, PageImage.byte d.img (addr+i) ≠ none)
    (eq : PageRead.read mem π p 4 =
      PageRead.read (PageImage.byte d.img) (PageModel.policy m 0) addr 4)
    (opened : m.slot = none) (mode : m.data = some r) (touch : ¬ addr+4 ≤ 12288) :
    checked mem π 4 p = none ∧ First π p 4 (12288-addr) r := by
  have bad : First (PageModel.policy m 0) addr 4 (12288-addr) r := by
    refine ⟨by omega,?_,?_⟩
    · intro i lt
      rw [PageModel.policy,if_pos (by omega),opened]
    · rw [PageModel.policy,if_neg (by omega),if_pos (by omega),mode]
  have miss := eq.trans ((PageRead.fault_iff mapped).mpr bad)
  exact ⟨fault miss,(PageRead.fault_exact.mp miss).1⟩

private theorem chosen (file : Supplied u f d) (p : Preload u g t)
    (wd : Words d x y) (wt : Words t v w) (s : Bool) :
    (∃ f', OwnerFiles.Leaf f' (pick d t s)) ∧
      Words (pick d t s) (if s then v else x) (if s then w else y) := by
  cases s
  · exact ⟨⟨_,OwnerFiles.leaf file⟩,wd⟩
  · exact ⟨⟨_,p.1⟩,wt⟩

theorem execute (base : Primary h u) (file : Supplied u f d) (p : Preload u g t)
    (placed : Placed b) (perm : ps.Perm (patches u d t a z b))
    (wd : Words d x y) (wt : Words t v w) (m : Mode) (di ax r12 : Nat) :
    AliasCPU.At u.app u.left u.right b.left b.right
      (words u d t a z m b ps) (cpu u d t a z m b ps) (policy m b)
      (start u.app di ax r12) (absolute u a z b
        (OwnerModel.run ⟨a,z,(pick d t a).p,(pick d t z).q⟩
          (if a then v else x) (if z then w else y) m)) := by
  let mem := memory u d t a z b ps
  let π := policy m b
  let ws := checked mem π 8
  let data := checked mem π 4
  have vd := AliasPlacement.valid base file
  have vt := p.1.valid base file
  have caller := base.2.2.1.2
  have first := base.fixed.first
  have second := base.fixed.second
  have cpuPlaced := placed.1.1
  obtain ⟨la,lb,lg,rg,ptr,ref⟩ := selected placed vd vt perm
  have ⟨_,ahi,_,_,bhi,_,_,_,lhi,_,_,rhi,_⟩ := vd
  have ga : ws u.frame.left.got = some (b.left+u.symA.value) := hit (app placed ahi) la
  have gb : ws u.frame.right.got = some (b.right+u.symB.value) := hit (app placed bhi) lb
  have slot : ws (b.left+u.a.request.got) = some (origin b a+8192) :=
    hit (left placed lhi) lg
  have peer : ws (b.right+u.b.request.got) = some (origin b z+8200) :=
    hit (right placed rhi) rg
  unfold OwnerModel.run
  cases opened : m.slot with
  | some r =>
    have stop : First π (origin b a+8192) 8 0 r :=
      PageRead.first_zero.mpr ((pointer placed m a (Nat.le_refl _) (by decide)).trans opened)
    have fail : ws (origin b a+8192) = none :=
      fault (PageRead.fault_exact.mpr ⟨stop,by intro i lt; omega⟩)
    exact PageCPU.slot_blocked (right := u.right) (data := data)
      caller first cpuPlaced ga slot fail stop di ax r12
  | none =>
    have pa := hit (readable placed a (Nat.le_refl _) (by decide) opened) ptr
    have pb := hit (readable placed z (show 8192 ≤ 8200 by decide) (by decide) opened) ref
    obtain ⟨⟨_,l⟩,vx,_⟩ := chosen file p wd wt a
    obtain ⟨⟨_,r⟩,_,vy⟩ := chosen file p wd wt z
    obtain ⟨lo,hi,_⟩ := l.bounds
    obtain ⟨_,_,lo',hi'⟩ := r.bounds
    have firstEq := transport placed vd vt perm a lo hi m
    have secondEq := transport placed vd vt perm z lo' hi' m
    have valA := value lo vx firstEq opened
    have valB := value lo' vy secondEq opened
    cases mode : m.data with
    | none =>
      exact AliasCPU.returned caller first second cpuPlaced ga gb slot peer pa pb
        (valA (.inl mode)) (valB (.inl mode)) di ax r12
    | some reason =>
      dsimp only
      split
      · rename_i safe
        split
        · rename_i safe'
          exact AliasCPU.returned caller first second cpuPlaced ga gb slot peer pa pb
            (valA (.inr safe)) (valB (.inr safe')) di ax r12
        · rename_i crosses
          obtain ⟨fail,stop⟩ := denied lo' hi' r.right secondEq opened mode crosses
          have blocked := AliasCPU.second caller first second cpuPlaced ga gb slot peer
            pa pb (valA (.inr safe)) fail stop di ax r12
          rw [Nat.add_assoc] at blocked
          exact blocked
      · rename_i crosses
        obtain ⟨fail,stop⟩ := denied lo hi l.left firstEq opened mode crosses
        have blocked := PageCPU.operand_blocked (right := u.right)
          caller first cpuPlaced ga slot pa fail stop
        rw [Nat.add_assoc] at blocked
        exact blocked di ax r12

theorem no_divergence (base : Primary h u) (file : Supplied u f d) (p : Preload u g t)
    (placed : Placed b) (perm : ps.Perm (patches u d t a z b)) (m : Mode) :
    ¬ Diverges u d t a z m b ps := by
  obtain ⟨_,_,wd⟩ := (OwnerFiles.leaf file).total
  obtain ⟨_,_,wt⟩ := p.1.total
  rintro ⟨di,ax,r12,live⟩
  exact (execute base file p placed perm wd wt m di ax r12).finite live

theorem observed_iff (base : Primary h u) (file : Supplied u f d) (p : Preload u g t)
    (placed : Placed b) (perm : ps.Perm (patches u d t a z b))
    (wd : Words d x y) (wt : Words t v w) :
    Observed u d t a z m b ps e ↔ e = OwnerModel.run ⟨a,z,(pick d t a).p,(pick d t z).q⟩
      (if a then v else x) (if z then w else y) m := by
  have run := execute base file p placed perm wd wt m
  constructor
  · rintro ⟨di,ax,r12,seen⟩
    exact (absolute_inj u a z b).mp (AliasCPU.At.unique placed.1.1 seen (run di ax r12))
  · rintro rfl
    exact ⟨0,0,0,run 0 0 0⟩

end AbiLean.OwnerCPU
