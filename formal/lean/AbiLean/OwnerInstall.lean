/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerLink
import AbiLean.OwnerPlacement

/-! Both providers have RELATIVE relocations, even when neither of a
provider's exports wins. Only the winning definitions supply GLOB_DAT
values. The inputs to the relocation loop are bytes and an ordered plan. -/
namespace AbiLean.OwnerInstall
open OwnerPlacement OwnerLink
open AliasFiles (Base Host Data Primary Supplied)
open OwnerFiles (Preload)
open DataPlan (Patch)
open RelayFiles (File)
open ElfLoad (word)

def bias (u : Base) (t : Data) (b : Bases) : NeededBinding.Biases := fun n =>
  if n = u.first then b.left else if n = u.second then b.right
  else if n = t.lib.name then b.extra else b.owner

def relocate (u : Base) (t : Data) (b : Bases) (w : RelayPatch.Write) : Patch :=
  ⟨RelayAddress.physical (bias u t b) w.slot,NeededBinding.address (bias u t b) w.target⟩

def Relative (d : Data) (base : Nat) (ps : List Patch) :=
  ∃ rel, GnuImage.read d.img (GnuTables.tag d.img 7) 48 = some rel ∧
    word rel 8 8 = 8 ∧ word rel 32 8 = 8 ∧
    ps = [⟨base+word rel 0 8,base+word rel 16 8⟩,
          ⟨base+word rel 24 8,base+word rel 40 8⟩]

def Installed (u : Base) (d t : Data) (b : Bases) (ps : List Patch) :=
  Admitted u d ∧ ∃ ws ls rs,
    RelayPatch.Plan (targets u d t) (requests u d) ws ∧
    Relative d b.owner ls ∧ Relative t b.extra rs ∧
    ps.Perm (ls ++ rs ++ ws.map (relocate u t b))

variable {h : Host} {u : Base} {d t : Data} {f g : File} {a z : Bool}
  {b : Bases} {ps : List Patch}

theorem relative_iff (ok : AliasTables.Provider d) (base : Nat) :
    Relative d base ps ↔ ps = [⟨base+8192,base+d.p⟩,⟨base+8200,base+d.q⟩] := by
  obtain ⟨rel,read,sa,ra,pa,sb,rb,pb⟩ := ok.relative
  simp [Relative,read,sa,ra,pa,sb,rb,pb]

theorem install_iff (base : Primary h u) (file : Supplied u f d) (p : Preload u g t) :
    Installed u d t b ps ↔ Ready u d t (left u t) (right u t) ∧
      ps.Perm (patches u d t (left u t) (right u t) b) := by
  have fixed := base.fixed
  have need : u.need ≠ t.lib.name := Ne.symm p.2.2.1
  have ta : t.lib.name ≠ u.first := p.2.2.2.1
  have tb : t.lib.name ≠ u.second := p.2.2.2.2.1
  have actual (a z : Bool) :
      [⟨b.owner+8192,b.owner+d.p⟩,⟨b.owner+8200,b.owner+d.q⟩,
       ⟨b.extra+8192,b.extra+t.p⟩,⟨b.extra+8200,b.extra+t.q⟩] ++
      (writes u d t a z).map (relocate u t b) = patches u d t a z b := by
    cases a <;> cases z <;>
      simp [writes,prior,relocate,bias,RelayAddress.physical,RelayAddress.base,
        RelayPatch.Write.slot,RelayPatch.Request.slot,NeededBinding.address,fixed.ca,fixed.cb,
        Ne.symm fixed.ab,patches,origin,file.slots.1,file.slots.2,ta,tb,need,
        p.1.2.slots.1,p.1.2.slots.2.1]
  simp only [Installed,relative_iff file.2.1,relative_iff p.1.2,
    ← RelayPatch.success_iff,commit_eq base file p]
  constructor
  · rintro ⟨ok,ws,ls,rs,plan,rfl,rfl,perm⟩
    split at plan
    · cases (Prod.mk.inj plan).2
    · rename_i peer
      split at plan
      · cases (Prod.mk.inj plan).2
      · rename_i slot
        cases (Prod.mk.inj plan).1
        exact ⟨(ready_iff base file p).mpr
          ⟨(admitted_iff base file).mp ok,peer,slot,rfl,rfl⟩,(actual _ _) ▸ perm⟩
  · rintro ⟨bound,perm⟩
    obtain ⟨_,peer,slot,_⟩ := (ready_iff base file p).mp bound
    exact ⟨bound.1,_,_,_,by rw [if_neg peer,if_neg slot],rfl,rfl,(actual _ _).symm ▸ perm⟩

end AbiLean.OwnerInstall
