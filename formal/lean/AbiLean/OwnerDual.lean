/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerCPU
import AbiLean.OwnerInstall

/-!
# The interposed case

A successful route must be justified by first matching definitions
in the actual lookup scope and an execution in the installed memory.
A failed symbol records the position after a successful prefix.
-/
namespace AbiLean.OwnerDual
open OwnerFiles OwnerModel OwnerLink OwnerInstall OwnerPlacement
open AliasFiles (Base Primary Supplied Host Data)
open RelayFiles (File)
open PageModel (Mode)

def route (d t : Data) (a z : Bool) : Route :=
  ⟨a,z,(pick d t a).p,(pick d t z).q⟩

def Live (u : Base) (d t : Data) (b : Bases) (m : Mode) (r : Report) :=
  ∃ a z ps, Ready u d t a z ∧ Installed u d t b ps ∧
    r.route = some (route d t a z) ∧ OwnerCPU.Observed u d t a z m b ps r.event

def Dual (u : Base) (d t : Data) (b : Bases) (m : Mode) (r : Report) :=
  (AliasLink.Version u d ∧ r = ⟨none,.version⟩) ∨
  (Stops u d t [] ⟨some u.second,u.b.request⟩ ∧ r = ⟨none,.missingPeer⟩) ∨
  ((∃ ws, Stops u d t ws ⟨some u.first,u.a.request⟩) ∧ r = ⟨none,.missingSlot⟩) ∨
  Live u d t b m r

variable {h : Host} {u : Base} {d t : Data} {f g : File} {x y v w : Nat}
  {b : Bases} {m : Mode} {r : Report}

def linked (d t : Data) (a z : Bool) (x y v w : Nat) (m : Mode) : Report :=
  let s := route d t a z
  ⟨some s,run s (if a then v else x) (if z then w else y) m⟩

theorem live_iff (base : Primary h u) (file : Supplied u f d) (p : Preload u g t)
    (placed : Placed b) (wd : Words d x y) (wt : Words t v w) :
    Live u d t b m r ↔ Ready u d t (left u t) (right u t) ∧
      r = linked d t (left u t) (right u t) x y v w m := by
  constructor
  · rintro ⟨a,z,ps,ok,inst,path,obs⟩
    obtain ⟨_,_,_,rfl,rfl⟩ := (ready_iff base file p).mp ok
    have perm := ((install_iff base file p).mp inst).2
    have hit := (OwnerCPU.observed_iff base file p placed perm wd wt).mp obs
    obtain ⟨q,e⟩ := r
    change q = _ at path
    change e = _ at hit
    rw [path,hit]
    exact ⟨ok,rfl⟩
  · rintro ⟨ok,rfl⟩
    exact ⟨_,_,_,ok,(install_iff base file p).mpr ⟨ok,.refl _⟩,rfl,
      (OwnerCPU.observed_iff base file p placed (.refl _) wd wt).mpr rfl⟩

theorem pair (d t : Data) (f g : File) (a z : Bool) (x y v w : Nat) (m : Mode) :
    bound (if a then facts g t v w else facts f d x y)
      (if z then facts g t v w else facts f d x y) a z m =
      linked d t a z x y v w m := by
  cases a <;> cases z <;> rfl

theorem dual_iff (base : Primary h u) (file : Supplied u f d) (p : Preload u g t)
    (placed : Placed b) (wd : Words d x y) (wt : Words t v w) :
    Dual u d t b m r ↔ r = resolveTwo (requireOf u) (facts f d x y) (facts g t v w) m := by
  rw [Dual,live_iff base file p placed wd wt,ready_iff base file p,peer_iff base file p,
    slot_iff base file p,AliasLink.version_iff base file,file.2.1.exports.2.2.1]
  change _ ↔ r = resolve (requireOf u) (facts f d x y) (facts g t v w)
    (left u t) (right u t) m
  unfold resolve
  rw [pair]
  change _ ↔ r = (if u.a.requirement.version ≠ d.slot.key.version then ⟨none,.version⟩
    else if NoPeer u d t then ⟨none,.missingPeer⟩
    else if NoSlot u d t then ⟨none,.missingSlot⟩
    else linked d t (left u t) (right u t) x y v w m)
  by_cases ver : u.a.requirement.version = d.slot.key.version <;>
    by_cases peer : NoPeer u d t <;> by_cases slot : NoSlot u d t <;> simp [ver,peer,slot]

theorem inspect_iff (base : Primary h u) (file : Supplied u f d) (p : Preload u g t)
    (placed : Placed b) :
    inspect h (some f) (some g) m = some r ↔ Dual u d t b m r := by
  obtain ⟨_,_,wd⟩ := (leaf file).total
  obtain ⟨_,_,wt⟩ := p.1.total
  have req := demand_iff.mpr ⟨_,base,rfl⟩
  rw [dual_iff base file p placed wd wt]
  simp [inspect,bind,req,offerOpt,projected (leaf file) wd,projected p.1 wt,evaluate,
    if_pos (required file),if_pos (earlier p),eq_comm]

end AbiLean.OwnerDual
