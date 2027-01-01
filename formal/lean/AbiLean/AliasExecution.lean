/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasAgreement
import AbiLean.AliasPlacement
import AbiLean.AliasCPU
import AbiLean.PageExecution

/-!
# From the installed image to both return PCs or a precise trap

Every successful binding produces the same projected event under all
legal placements, physical write orders and initial register values.
The calls share one relocated memory and one permission policy.
-/
namespace AbiLean.AliasExecution
open AliasFiles AliasPlacement AliasModel
open PageModel (policy Mode)
open PageRead (Denial Policy Allowed First)
open PagePlacement (Placed)
open PageExecution (checked)
open DataPlacement (Bases)
open DataPlan (Patch)
open RelayFiles (File)
open AliasCPU (start)

def absolute (u : Base) (b : Bases) : Event → Event
  | .first off addr k why => .first (b.left+(u.symA.value+off)) (b.owner+addr) k why
  | .second x off addr k why => .second x (b.right+(u.symB.value+off)) (b.owner+addr) k why
  | e => e

def words (u : Base) (d : Data) (m : Mode) (b : Bases) (ps : List Patch) :=
  checked (memory u d b ps) (policy m b.owner) 8

def cpu (u : Base) (d : Data) (m : Mode) (b : Bases) (ps : List Patch) :=
  DataCPU.body u.left u.right b.left b.right (words u d m b ps)
    (checked (memory u d b ps) (policy m b.owner) 4)

def Observed (u : Base) (d : Data) (m : Mode) (b : Bases) (ps : List Patch) (e : Event) :=
  ∃ di ax r12, AliasCPU.At u.app u.left u.right b.left b.right (words u d m b ps)
    (cpu u d m b ps) (policy m b.owner) (start u.app di ax r12) (absolute u b e)

def Diverges (u : Base) (d : Data) (m : Mode) (b : Bases) (ps : List Patch) :=
  ∃ di ax r12, ∀ n, ∃ r, RelayCPU.run u.app (words u d m b ps) (cpu u d m b ps)
    n (start u.app di ax r12) = some (.live r)

def Runs (h : Host) (c : Option File) (m : Mode) (b : Bases) (e : Event) :=
  ∃ u f d ps, c = some f ∧ Primary h u ∧ Supplied u f d ∧ Install u d b ps ∧
    Observed u d m b ps e

variable {u : Base} {d : Data} {h : Host} {f : File} {c : Option File}
  {b : Bases} {ps : List Patch} {m : Mode} {e v : Event}
  {mem : DataMemory.Memory} {π : Policy} {p n x k : Nat} {r : Denial}

theorem absolute_inj (u : Base) (b : Bases) : absolute u b e = absolute u b v ↔ e = v := by
  cases e <;> cases v <;> simp [absolute]

theorem transport (ok : Valid u d) (placed : Placed b) (perm : ps.Perm (patches u d b))
    (lo : 8208 ≤ p) (hi : p+4 ≤ 16384) (m : Mode) :
    PageRead.read (memory u d b ps) (policy m b.owner) (b.owner+p) 4 =
      PageRead.read (PageImage.byte d.img) (policy m 0) p 4 := by
  apply PageRead.transport
  · exact operand placed ok perm lo hi
  · intro i _
    rw [Nat.add_assoc,PageExecution.bias]

private theorem hit (allow : Allowed π p n) (ok : DataMemory.load mem p n = some x) :
    checked mem π n p = some x := by
  simp only [checked,PageRead.value_iff.mpr ⟨allow,ok⟩]

private theorem fault (denied : PageRead.read mem π p n = some (.fault k r)) :
    checked mem π n p = none := by simp only [checked,denied]

private theorem clear {base : Nat} (apart : p+n ≤ base+8192 ∨ base+16384 ≤ p) :
    Allowed (policy m base) p n := by
  intro i lt
  rw [policy,if_neg (by omega),if_neg (by omega)]

theorem execute (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (patches u d b)) (obs : Access d m e) (di ax r12 : Nat) :
    AliasCPU.At u.app u.left u.right b.left b.right (words u d m b ps)
      (cpu u d m b ps) (policy m b.owner) (start u.app di ax r12) (absolute u b e) := by
  let mem := memory u d b ps
  let π := policy m b.owner
  let ws := checked mem π 8
  let data := checked mem π 4
  have ok := valid base file
  have caller := base.2.2.1.2
  have first := base.fixed.first
  have second := base.fixed.second
  obtain ⟨a,z,g,s,p,q⟩ := slots placed ok perm
  obtain ⟨pl,ph,ql,qh⟩ := file.bounds
  have left := transport ok placed perm pl ph m
  have right := transport ok placed perm ql qh m
  have lo := placed.2.1.1
  have sep := placed.2.2.2
  unfold Valid at ok
  have ga : ws u.frame.left.got = some (b.left+u.symA.value) := hit (clear (by omega)) a
  have gb : ws u.frame.right.got = some (b.right+u.symB.value) := hit (clear (by omega)) z
  have slot : ws (b.left+u.a.request.got) = some (b.owner+8192) := hit (clear (by omega)) g
  have peer : ws (b.right+u.b.request.got) = some (b.owner+8200) := hit (clear (by omega)) s
  have ptr (opened : m.slot = none) : ws (b.owner+8192) = some (b.owner+d.p) :=
    hit (fun i lt => (if_pos (by omega) : policy m b.owner (b.owner+8192+i) = m.slot).trans opened) p
  have ref (opened : m.slot = none) : ws (b.owner+8200) = some (b.owner+d.q) :=
    hit (fun i lt => (if_pos (by omega) : policy m b.owner (b.owner+8200+i) = m.slot).trans opened) q
  have value {addr x} (allow : Allowed (policy m 0) addr 4)
      (read : DataMemory.load (PageImage.byte d.img) addr 4 = some x)
      (eq : PageRead.read mem π (b.owner+addr) 4 =
        PageRead.read (PageImage.byte d.img) (policy m 0) addr 4) :
      data (b.owner+addr) = some x := by
    simp only [data,checked,eq,PageRead.value_iff.mpr ⟨allow,read⟩]
  cases obs with
  | slot closed =>
    have denied : First π (b.owner+8192) 8 0 _ :=
      PageRead.first_zero.mpr ((if_pos (by omega) :
        policy m b.owner (b.owner+8192) = m.slot).trans closed)
    have failed : ws (b.owner+8192) = none :=
      fault (PageRead.fault_exact.mpr ⟨denied,by intro i lt; omega⟩)
    exact PageCPU.slot_blocked (right := u.right) (data := data)
      caller first placed.1 ga slot failed denied di ax r12
  | first opened fail =>
    have miss := left.trans ((PageRead.fault_iff file.left).mpr fail)
    have blocked := PageCPU.operand_blocked (right := u.right) (data := data)
      caller first placed.1 ga slot (ptr opened) (fault miss) (PageRead.fault_exact.mp miss).1
    rw [Nat.add_assoc] at blocked
    exact blocked di ax r12
  | second opened allow read fail =>
    have miss := right.trans ((PageRead.fault_iff file.right).mpr fail)
    have blocked := AliasCPU.second caller first second placed.1 ga gb slot peer
      (ptr opened) (ref opened) (value allow read left) (fault miss) (PageRead.fault_exact.mp miss).1
      di ax r12
    rw [Nat.add_assoc] at blocked
    exact blocked
  | returned opened allow read permit next =>
    exact AliasCPU.returned caller first second placed.1 ga gb slot peer
      (ptr opened) (ref opened) (value allow read left) (value permit next right) di ax r12

theorem no_divergence (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (installed : Install u d b ps) (m : Mode) : ¬ Diverges u d m b ps := by
  obtain ⟨_,obs⟩ := total file m
  rintro ⟨di,ax,r12,live⟩
  exact (execute base file placed ((install_iff base file).mp installed).2 obs di ax r12).finite live

theorem all_orders (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (installed : Install u d b ps) :
    Observed u d m b ps e ↔ inspect h (some f) m = some e := by
  obtain ⟨bound,perm⟩ := (install_iff base file).mp installed
  obtain ⟨v,obs⟩ := total file m
  have run := execute base file placed perm obs
  rw [(Seen.ran base rfl file bound obs).checked,Option.some.injEq]
  constructor
  · rintro ⟨di,ax,r12,seen⟩
    exact (absolute_inj u b).mp (AliasCPU.At.unique placed.1 (run di ax r12) seen)
  · rintro rfl
    exact ⟨0,0,0,run 0 0 0⟩

theorem runs_iff (placed : Placed b) :
    Runs h c m b e ↔ Seen h c m e ∧ ¬ Rejected e := by
  constructor
  · rintro ⟨u,f,d,ps,rfl,base,file,install,obs⟩
    have seen := inspect_iff.mp ((all_orders base file placed install).mp obs)
    refine ⟨seen,?_⟩
    obtain ⟨_,_,_,hit⟩ := obs
    cases e <;> simp [Rejected] <;> exact False.elim hit
  · rintro ⟨seen,ok⟩
    cases seen with
    | ran base present file bound obs =>
      have inst := (install_iff (b := b) base file).mpr ⟨bound,List.Perm.refl _⟩
      exact ⟨_,_,_,_,present,base,file,inst,0,0,0,execute base file placed (.refl _) obs 0 0 0⟩
    | _ => exact (ok trivial).elim

end AbiLean.AliasExecution
