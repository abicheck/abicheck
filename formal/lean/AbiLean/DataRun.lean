/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataAgreement
import AbiLean.DataExecution

/-!
# From the graph and RELA bytes to execution

The deployment relation starts with a lookup plan and the actual relative
relocation record. It permits any physical interleaving of the four writes.
The observed registers and exit are read from the CPU, independently of
the evaluator and of any expected operands.
-/
namespace AbiLean.DataRun
open DataFiles DataAgreement DataLink DataExecution
open DataPlacement (Bases Placed patches)
open DataPlan (Patch)
open RelayFiles (File)
open RelayPatch (Write Plan)
open ElfLoad (word)

def bias (u : Base) (b : Bases) : NeededBinding.Biases := fun x =>
  if x = u.first then b.left else if x = u.second then b.right else b.owner

def relocate (u : Base) (b : Bases) (w : Write) : Patch :=
  ⟨RelayAddress.physical (bias u b) w.slot,NeededBinding.address (bias u b) w.target⟩

def relative (b : Bases) (rel : DsoLoad.Bytes) : Patch :=
  ⟨b.owner + word rel 0 8,b.owner + word rel 16 8⟩

def Install (u : Base) (d : Data) (b : Bases) (ps : List Patch) : Prop :=
  let w := world u (some d)
  Bound u d ∧ ∃ ws rel, Plan w.targets (w.requests (schedule u)) ws ∧
    GnuImage.read d.img (GnuTables.tag d.img 7) 24 = some rel ∧ word rel 8 8 = 8 ∧
    ps.Perm (relative b rel :: ws.map (relocate u b))

def Runs (h : Host) (c : Option File) (b : Bases) (x y status : Nat) : Prop :=
  ∃ u f d ps, c = some f ∧ Primary h u ∧ Supplied u f d ∧ Install u d b ps ∧
    DataCPU.Observation u.app (words u d b ps) (body u d b ps) x y status

variable {h : Host} {c : Option File} {u : Base} {f : File} {d : Data}
  {b : Bases} {ps : List Patch} {x y status : Nat}

private theorem applied (base : Primary h u) (d : Data) (b : Bases) :
    (writes u d).map (relocate u b) = (patches (layout u d) b).tail := by
  obtain ⟨_,_,_,_,_,_,_,_,_,⟨_,_,ab,ca,cb,_⟩⟩ := base
  simp [writes,relocate,RelayAddress.physical,RelayAddress.base,
    RelayPatch.Write.slot,RelayPatch.Request.slot,NeededBinding.address,bias,
    ca,cb,Ne.symm ab,patches,layout]

/-- No alias or extra patch is assumed away in execution. The computed
addresses follow from the first matching definitions and RELA record. -/
theorem install_export_iff (base : Primary h u) (file : DataLink.Export u d)
    (rela : ∃ rel, GnuImage.read d.img (GnuTables.tag d.img 7) 24 = some rel ∧
      word rel 0 8 = d.slot.value ∧ word rel 8 8 = 8 ∧ word rel 16 8 = d.info.addend ∧
      d.info.addend < 2^63) :
    Install u d b ps ↔ Bound u d ∧ ps.Perm (patches (layout u d) b) := by
  obtain ⟨rel,hit,slot,kind,addend,_⟩ := rela
  have actual : relative b rel :: (writes u d).map (relocate u b) =
      patches (layout u d) b := by
    rw [applied base,relative,slot,addend]
    rfl
  have winners (bound : Bound u d) :=
    (RelayLink.ready_iff.mp ((DataLink.Export.ready_iff base file).mpr
      ((DataLink.Export.binds_iff base file).mp bound))).2.2
  constructor
  · rintro ⟨bound,ws,record,plan,read,_,perm⟩
    have eq := (RelayPatch.success_iff.mpr plan).symm.trans
      (RelayPatch.success_iff.mpr (winners bound))
    cases Prod.mk.inj eq |>.1
    cases Option.some.inj (read.symm.trans hit)
    exact ⟨bound,actual ▸ perm⟩
  · rintro ⟨bound,perm⟩
    exact ⟨bound,_,rel,winners bound,hit,kind,actual.symm ▸ perm⟩

theorem install_iff (base : Primary h u) (file : Supplied u f d) :
    Install u d b ps ↔ Bound u d ∧ ps.Perm (patches (layout u d) b) :=
  install_export_iff base (DataLink.exported file)
    (file.2.1.relative (s := d.slot) (by simp [file.2.2.1]))

theorem all_orders (base : Primary h u) (file : Supplied u f d)
    (placed : Placed b) (installed : Install u d b ps) :
    DataCPU.Observation u.app (words u d b ps) (body u d b ps) x y status ↔
      inspect h (some f) = some (.returned x y) ∧ status = NeededMachine.result x y % 256 := by
  obtain ⟨bound,perm⟩ := (install_iff base file).mp installed
  obtain ⟨a,first⟩ := file.operand
  obtain ⟨z,second⟩ := base.operand
  have seen := (Seen.returned base file bound first second).checked
  rw [observation_iff base file placed perm first second,seen]
  simp only [Option.some.injEq,Event.returned.injEq]
  constructor
  · rintro ⟨rfl,rfl,rfl⟩
    exact ⟨⟨rfl,rfl⟩,rfl⟩
  · rintro ⟨⟨rfl,rfl⟩,rfl⟩
    exact ⟨rfl,rfl,rfl⟩

theorem runs_iff (placed : Placed b) : Runs h c b x y status ↔
    inspect h c = some (.returned x y) ∧ status = NeededMachine.result x y % 256 := by
  constructor
  · rintro ⟨_,_,_,_,rfl,base,file,installed,obs⟩
    exact (all_orders base file placed installed).mp obs
  · rintro ⟨hit,exit⟩
    obtain ⟨u,f,d,rfl,base,file,bound,_,_⟩ := returned_iff.mp (inspect_iff.mp hit)
    have installed := (install_iff (b := b) base file).mpr
      ⟨bound,List.Perm.refl (patches (layout u d) b)⟩
    exact ⟨u,f,d,_,rfl,base,file,installed,(all_orders base file placed installed).mpr ⟨hit,exit⟩⟩

theorem possible : ∃ b, Placed b := ⟨⟨0x402000,0x404000,0x406000⟩,by decide⟩

theorem projection : inspect h c = some (.returned x y) ↔
    ∃ b status, Placed b ∧ Runs h c b x y status := by
  constructor
  · intro ok
    obtain ⟨b,good⟩ := possible
    exact ⟨b,_,good,(runs_iff good).mpr ⟨ok,rfl⟩⟩
  · rintro ⟨_,_,good,run⟩
    exact ((runs_iff good).mp run).1

end AbiLean.DataRun
