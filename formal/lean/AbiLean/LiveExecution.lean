/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveExact

/-!
# Hand the memory left by the relocation loop to the caller

The write sequence in the CPU's memory is the sequence produced by Run.
A refusal has no route and executes neither reader. A trap in the second
reader retains the result of the first.
-/
namespace AbiLean.LiveExecution
open LiveInstall (Order)
open LivePlan (Status)
open AliasFiles (Host Base Primary Supplied Data)
open OwnerFiles (Preload)
open OwnerPlacement (Bases Placed)
open OwnerModel (Report)
open PageModel (Mode)
open DataPlan (Patch)
open RelayFiles (File)

def finish (ready : Bool → Bool → Prop) (r : Report) : Status → Prop
  | .version => r = ⟨none,.version⟩
  | .missingPeer => r = ⟨none,.missingPeer⟩
  | .missingSlot => r = ⟨none,.missingSlot⟩
  | .ready a z => ready a z

def first (u : Base) (d : Data) (m : Mode) (b : Bases) (r : Report)
    (ps : List Patch) (_a _z : Bool) : Prop :=
  ∃ e, AliasExecution.Observed u d m b.toBases ps e ∧ OwnerSingle.attach d e = r

def both (u : Base) (d t : Data) (m : Mode) (b : Bases) (r : Report)
    (ps : List Patch) (a z : Bool) : Prop :=
  ∃ e, OwnerCPU.Observed u d t a z m b ps e ∧
    r = ⟨some (OwnerDual.route d t a z),e⟩

def Single (o : Order) (u : Base) (d : Data) (m : Mode) (b : Bases) (r : Report) :=
  ∃ ps s, LiveInstall.Single o u d b ps s ∧ finish (first u d m b r ps) r s

def Dual (o : Order) (u : Base) (d t : Data) (m : Mode) (b : Bases) (r : Report) :=
  ∃ ps s, LiveInstall.Dual o u d t b ps s ∧ finish (both u d t m b r ps) r s

variable {h : Host} {u : Base} {d t : Data} {f g : File} {b : Bases}
  {o : Order} {m : Mode} {r : Report}

private theorem specialize {run : List Patch → Status → Prop} {tape : LiveLoop.Tape Status}
    {k : List Patch → Status → Prop}
    (eq : ∀ {ps s}, run ps s ↔ ps = tape.writes ∧ s = tape.stop) :
    (∃ ps s, run ps s ∧ k ps s) ↔ k tape.writes tape.stop := by
  constructor
  · rintro ⟨ps,s,steps,obs⟩
    obtain ⟨rfl,rfl⟩ := eq.mp steps
    exact obs
  · intro obs
    exact ⟨_,_,eq.mpr ⟨rfl,rfl⟩,obs⟩

theorem single_exact (base : Primary h u) (file : Supplied u f d)
    (ok : LiveExact.singleOK u d b = true) (placed : Placed b) :
    Single o u d m b r ↔ OwnerModel.inspect h (some f) none m = some r := by
  unfold Single
  rw [specialize (tape := o.plan (LivePlan.single u d b))
      (k := fun ps s => finish (first u d m b r ps) r s)
      (LiveExact.single_iff base file ok placed),
    LivePlan.single_eq base file,OwnerSingle.plain base file]
  change _ ↔ OwnerSingle.attach d <$> AliasModel.inspect h (some f) m = some r
  have eval : AliasModel.inspect h (some f) m = AliasModel.evaluate u d m := by
    simp only [AliasModel.inspect,AliasFiles.parseBase_iff.mpr base,bind,Option.some_bind,
      AliasFiles.parseData_iff.mpr file]
  by_cases ver : u.a.requirement.version ∉ d.lib.versions
  · rw [if_pos ver,eval,AliasModel.evaluate,if_pos ver,Option.map_some,Option.some.injEq]
    exact eq_comm
  rw [if_neg ver]
  by_cases peer : u.b.request.key ≠ d.peer.key
  · rw [if_pos peer,eval,AliasModel.evaluate,if_neg ver,if_pos peer,Option.map_some,
      Option.some.injEq]
    exact eq_comm
  rw [if_neg peer]
  by_cases slot : u.a.request.key ≠ d.slot.key
  · rw [if_pos slot,eval,AliasModel.evaluate,if_neg ver,if_neg peer,if_pos slot,
      Option.map_some,Option.some.injEq]
    exact eq_comm
  rw [if_neg slot,Option.map_eq_some]
  have bound := (AliasLink.binds_iff base file).mpr
    ⟨Classical.byContradiction ver,Classical.byContradiction peer,Classical.byContradiction slot⟩
  have installed := (AliasPlacement.install_iff (b := b.toBases) base file).mpr
    ⟨bound,o.perm _⟩
  change first u d m b r (o.arrange (AliasPlacement.patches u d b.toBases)) false false ↔ _
  simp only [first,AliasExecution.all_orders base file placed.1 installed]

theorem dual_exact (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : LiveExact.dualOK u d t b = true) (placed : Placed b) :
    Dual o u d t m b r ↔ OwnerModel.inspect h (some f) (some g) m = some r := by
  obtain ⟨x,y,wd⟩ := (OwnerFiles.leaf file).total
  obtain ⟨v,w,wt⟩ := pre.1.total
  unfold Dual
  rw [specialize (tape := o.plan (LivePlan.dual u d t b))
      (k := fun ps s => finish (both u d t m b r ps) r s)
      (LiveExact.dual_iff base file pre ok placed),
    LivePlan.dual_eq base file pre,OwnerDual.inspect_iff base file pre placed,
    OwnerDual.dual_iff base file pre placed wd wt]
  let a := OwnerLink.left u t
  let z := OwnerLink.right u t
  change _ ↔ r = OwnerModel.resolve (OwnerModel.requireOf u) (OwnerModel.facts f d x y)
    (OwnerModel.facts g t v w) a z m
  unfold OwnerModel.resolve
  rw [OwnerDual.pair]
  change _ ↔ r = (if u.a.requirement.version ≠ d.slot.key.version then ⟨none,.version⟩
    else if OwnerLink.NoPeer u d t then ⟨none,.missingPeer⟩
    else if OwnerLink.NoSlot u d t then ⟨none,.missingSlot⟩
    else OwnerDual.linked d t a z x y v w m)
  by_cases ver : u.a.requirement.version ≠ d.slot.key.version
  · rw [if_pos ver,if_pos ver]; rfl
  rw [if_neg ver,if_neg ver]
  by_cases peer : OwnerLink.NoPeer u d t
  · rw [if_pos peer,if_pos peer]; rfl
  rw [if_neg peer,if_neg peer]
  by_cases slot : OwnerLink.NoSlot u d t
  · rw [if_pos slot,if_pos slot]; rfl
  rw [if_neg slot,if_neg slot]
  let ps := OwnerPlacement.patches u d t a z b
  change both u d t m b r (o.arrange (LivePlan.interleave ps)) a z ↔ _
  have perm := (o.perm (LivePlan.interleave ps)).trans (LivePlan.interleave_perm ps)
  simp only [both,OwnerCPU.observed_iff base file pre placed perm wd wt,
    exists_eq_left]
  <;> rfl

theorem single_iff (base : Primary h u) (file : Supplied u f d)
    (ok : LiveRead.guard h (some f) none = true) (placed : Placed b) :
    Single o u d m b r ↔ OwnerModel.inspect h (some f) none m = some r :=
  single_exact base file (LiveExact.single_guard base file ok placed) placed

theorem dual_iff (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : LiveRead.guard h (some f) (some g) = true) (placed : Placed b) :
    Dual o u d t m b r ↔ OwnerModel.inspect h (some f) (some g) m = some r :=
  dual_exact base file pre (LiveExact.dual_guard base file pre ok placed) placed

end AbiLean.LiveExecution
