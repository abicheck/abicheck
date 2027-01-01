/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageModel

/-!
# Projecting the absolute, permission-checked instruction run

The CPU uses a single relocated byte map with both load widths. Denials
are applied to absolute addresses. Failed decoding is never sufficient
to observe a trap. We require the actual instruction, RAX, denied byte
and a stopped execution in PageCPU.Observed.
-/
namespace AbiLean.PageExecution
open DataFiles (Host Base Data Primary)
open RelayFiles (File)
open PageFiles (Supplied valid)
open DataPlacement (Bases patches)
open PagePlacement (Placed)
open DataExecution (layout)
open PageModel (Access Mode policy Seen inspect)
open PageCPU (Outcome)
open PageRead (Denial Policy Allowed First)
open DataPlan (Patch)

def memory (u : Base) (d : Data) (b : Bases) (ps : List Patch) :=
  DataPlan.applyAll (PagePlacement.initial u.app u.left u.right (PageImage.byte d.img) b) ps

def checked (mem : DataMemory.Memory) (π : Policy) (n : Nat) : DsoCall.Words := fun p =>
  match PageRead.read mem π p n with
  | some (.value v) => some v
  | _ => none

def absolute (u : Base) (b : Bases) : Outcome → Outcome
  | .fault pc addr k why => .fault (b.left+(u.symA.value+pc)) (b.owner+addr) k why
  | .returned x y status => .returned x y status

def Observed (u : Base) (d : Data) (m : Mode) (b : Bases) (ps : List Patch) (out : Outcome) :=
  let π := policy m b.owner
  let words := checked (memory u d b ps) π 8
  let data := checked (memory u d b ps) π 4
  let cpu := DataCPU.body u.left u.right b.left b.right words data
  PageCPU.Observed u.app u.left b.left words cpu π out

/-- An infinite execution must still be live after every finite prefix. -/
def Diverges (u : Base) (d : Data) (m : Mode) (b : Bases) (ps : List Patch) :=
  let π := policy m b.owner
  let words := checked (memory u d b ps) π 8
  let data := checked (memory u d b ps) π 4
  let cpu := DataCPU.body u.left u.right b.left b.right words data
  ∃ di ax r12, ∀ n, ∃ r,
    RelayCPU.run u.app words cpu n (.live ⟨u.app.entry,di,ax,r12,none⟩) = some (.live r)

def Runs (h : Host) (c : Option File) (m : Mode) (b : Bases) (o : Outcome) : Prop :=
  ∃ u f d ps, c = some f ∧ Primary h u ∧ Supplied u f d ∧ DataRun.Install u d b ps ∧
    Observed u d m b ps (absolute u b o)

variable {h : Host} {c : Option File} {f : File} {u : Base} {d : Data}
  {b : Bases} {ps : List Patch} {m : Mode} {o v : Outcome}
  {mem : DataMemory.Memory} {π : Policy} {p n x k : Nat} {r : Denial}

theorem absolute_inj (u : Base) (b : Bases) : absolute u b o = absolute u b v ↔ o = v := by
  cases o <;> cases v <;> simp [absolute]

private theorem hit (allow : Allowed π p n) (ok : DataMemory.load mem p n = some x) :
    checked mem π n p = some x := by
  simp only [checked,PageRead.value_iff.mpr ⟨allow,ok⟩]

private theorem fault (denied : PageRead.read mem π p n = some (.fault k r)) :
    checked mem π n p = none := by simp only [checked,denied]

private theorem caller (placed : Placed b) (stop : p+n ≤ 0x402000) :
    Allowed (policy m b.owner) p n := by
  have start := placed.2.1.1
  intro i lt
  rw [policy,if_neg (by omega),if_neg (by omega)]

private theorem reader (placed : Placed b) (stop : p+n ≤ 8192) :
    Allowed (policy m b.owner) (b.left+p) n := by
  have sep := placed.2.2.2.1
  intro i lt
  rw [policy,if_neg (by omega),if_neg (by omega)]

private theorem pointer (file : Supplied u f d) (m : Mode) (b : Bases) (i : Nat) (lt : i < 8) :
    policy m b.owner (b.owner+d.slot.value+i) = m.slot := by
  obtain ⟨lo,hi,_⟩ := file.slot
  rw [policy,if_pos (by omega)]

theorem bias (m : Mode) (base p : Nat) :
    policy m base (base+p) = policy m 0 p := by
  simp [policy]

theorem transport (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (patches (layout u d) b)) (m : Mode) :
    PageRead.read (memory u d b ps) (policy m b.owner) (b.owner+d.info.addend) 4 =
      PageRead.read (PageImage.byte d.img) (policy m 0) d.info.addend 4 := by
  apply PageRead.transport
  · exact PagePlacement.operand placed (valid base file) perm
  · intro i _
    rw [Nat.add_assoc,bias]

/-- Either the machine exits or it stops at precisely the predicted
denial. The quantifiers include every order of the four writes, even
when the post-binding policy invalidates the pointer slot itself. -/
private theorem complete (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (patches (layout u d) b)) (access : Access u d m o) :
    (Observed u d m b ps v ↔ v = absolute u b o) ∧ ¬ Diverges u d m b ps := by
  let mem := memory u d b ps
  let π := policy m b.owner
  let words := checked mem π 8
  let data := checked mem π 4
  have ok := valid base file
  have code := base.2.2.1.2
  obtain ⟨first,second⟩ := DataExecution.instructions base
  have slots := PagePlacement.slots placed ok perm
    (PagePlacement.initial u.app u.left u.right (PageImage.byte d.img) b)
  obtain ⟨a,b',g,s⟩ := slots
  have lo := show u.frame.left.got+8 ≤ 0x402000 from ok.2.1
  have hi := show u.frame.right.got+8 ≤ 0x402000 from ok.2.2.2.2.1
  have got := show u.a.request.got+8 ≤ 8192 from ok.2.2.2.2.2.2.2.2.1
  have left : words u.frame.left.got = some (b.left+u.symA.value) := hit (caller placed lo) a
  have right : words u.frame.right.got = some (b.right+u.symB.value) := hit (caller placed hi) b'
  have glob : words (b.left+u.a.request.got) = some (b.owner+d.slot.value) :=
    hit (reader placed got) g
  have ptr (opened : m.slot = none) :
      words (b.owner+d.slot.value) = some (b.owner+d.info.addend) :=
    hit (fun i lt => (pointer file m b i lt).trans opened) s
  have same := transport base file placed perm m
  cases access with
  | slot closed =>
    have denied : First π (b.owner+d.slot.value) 8 0 _ :=
      PageRead.first_zero.mpr ((pointer file m b 0 (by decide)).trans closed)
    have failed : words (b.owner+d.slot.value) = none :=
      fault (PageRead.fault_exact.mpr ⟨denied,by intro i lt; omega⟩)
    have blocked := PageCPU.slot_blocked (right := u.right) (data := data)
      code first placed.1 left glob failed denied
    exact ⟨blocked.iff,by
      rintro ⟨di,ax,r12,infinite⟩
      exact (blocked di ax r12).finite infinite⟩
  | @operand i why opened localHit =>
    have miss := (PageRead.fault_iff file.total).mpr localHit
    rw [← same] at miss
    have blocked := PageCPU.operand_blocked (right := u.right) (data := data) code first
      placed.1 left glob (ptr opened) (fault miss) (PageRead.fault_exact.mp miss).1
    rw [Nat.add_assoc] at blocked
    exact ⟨blocked.iff,by
      rintro ⟨di,ax,r12,infinite⟩
      exact (blocked di ax r12).finite infinite⟩
  | @returned x y opened allow xv yv =>
    have value : data (b.owner+d.info.addend) = some x := by
      have good := same.trans (PageRead.value_iff.mpr ⟨allow,xv⟩)
      simp only [data,mem,π,checked,good]
    have range : 0x400000 ≤ u.frame.ptr ∧ u.frame.ptr+8 ≤ 0x401000 := by
      obtain ⟨_,_,_,_,_,_,_,_,_,_,_,start,stop,_⟩ := code
      exact ⟨start,stop⟩
    have recVal : data (u.frame.ptr+4) = some y :=
      hit (caller placed (by omega)) (PagePlacement.record placed ok perm range
        ((DataImage.ordinary base.1).word yv).1)
    have done := DataCPU.execute code first second placed.1
      left right glob (ptr opened) value recVal
    refine ⟨PageCPU.returned_iff done,?_⟩
    rintro ⟨di,ax,r12,infinite⟩
    obtain ⟨_,live⟩ := infinite 18
    cases Option.some.inj (live.symm.trans (done di ax r12).2.2)

theorem observed_iff (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (patches (layout u d) b)) (access : Access u d m o) :
    Observed u d m b ps v ↔ v = absolute u b o :=
  (complete base file placed perm access).1

theorem no_divergence (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (installed : DataRun.Install u d b ps) (m : Mode) : ¬ Diverges u d m b ps := by
  obtain ⟨o,access⟩ := PageModel.access_exists base file m
  exact (complete (v := o) base file placed
    ((PageFiles.install_iff base file).mp installed).2 access).2

theorem all_orders (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (installed : DataRun.Install u d b ps) :
    Observed u d m b ps (absolute u b o) ↔ inspect h (some f) m = some (.ran o) := by
  obtain ⟨linked,perm⟩ := (PageFiles.install_iff base file).mp installed
  obtain ⟨t,access⟩ := PageModel.access_exists base file m
  have seen := (Seen.ran base rfl file linked access).checked
  rw [observed_iff base file placed perm access,absolute_inj,seen]
  simp [eq_comm]

theorem runs_iff (placed : Placed b) :
    Runs h c m b o ↔ inspect h c m = some (.ran o) := by
  constructor
  · rintro ⟨_,_,_,_,rfl,base,file,installed,obs⟩
    exact (all_orders base file placed installed).mp obs
  · intro ok
    cases PageModel.inspect_iff.mp ok with
    | ran base present file linked access =>
      have installed := (PageFiles.install_iff (b := b) base file).mpr
        ⟨linked,List.Perm.refl _⟩
      exact ⟨_,_,_,_,present,base,file,installed,
        (observed_iff base file placed (.refl _) access).mpr rfl⟩

theorem projection :
    inspect h c m = some (.ran o) ↔ ∃ b, Placed b ∧ Runs h c m b o := by
  constructor
  · intro ok
    obtain ⟨b,placed⟩ := PagePlacement.possible
    exact ⟨b,placed,(runs_iff placed).mpr ok⟩
  · rintro ⟨_,placed,run⟩
    exact (runs_iff placed).mp run

end AbiLean.PageExecution
