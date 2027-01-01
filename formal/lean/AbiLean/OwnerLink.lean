/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerFiles

/-!
# Precedence among two providers of versioned data

Version admission uses the graph rooted at the executable. The extra
leaf is already mapped, has a distinct name and has no imports. Its
definitions precede the graph's targets. A name error requires failure
of a particular request after a successfully resolved prefix.
-/
namespace AbiLean.OwnerLink
open AliasFiles (Base Host Data Primary Supplied)
open AliasLink (world schedule)
open OwnerFiles (Preload)
open RelayFiles (File)
open RelayPatch (Plan Request Write commit Missing)
open NeededBinding (Target Key matchesKey)
open DsoScope (pick)

def targets (u : Base) (d t : Data) :=
  NeededBinding.scope [t.lib] ++ (world u (some d)).targets

def requests (u : Base) (d : Data) := (world u (some d)).requests (schedule u)

def left (u : Base) (t : Data) := decide (t.slot.key = u.a.request.key)
def right (u : Base) (t : Data) := decide (t.peer.key = u.b.request.key)

def prior (u : Base) (d t : Data) (z : Bool) : Write :=
  ⟨⟨some u.second,u.b.request⟩,if z then ⟨t.lib.name,t.peer⟩ else ⟨u.need,d.peer⟩⟩

def writes (u : Base) (d t : Data) (a z : Bool) : List Write :=
  [prior u d t z,⟨⟨some u.first,u.a.request⟩,if a then ⟨t.lib.name,t.slot⟩ else ⟨u.need,d.slot⟩⟩,
   ⟨⟨none,u.frame.left⟩,⟨u.first,u.symA⟩⟩,
   ⟨⟨none,u.frame.right⟩,⟨u.second,u.symB⟩⟩]

def Admitted (u : Base) (d : Data) :=
  let w := world u (some d)
  NeededLink.AllFiles w.app w.libs ∧ RelayLink.Versions w

def Stops (u : Base) (d t : Data) (ws : List Write) (r : Request) :=
  Admitted u d ∧ ∃ pre post, requests u d = pre ++ r :: post ∧
    Plan (targets u d t) pre ws ∧ Missing (targets u d t) r

def Ready (u : Base) (d t : Data) (a z : Bool) :=
  Admitted u d ∧ Plan (targets u d t) (requests u d) (writes u d t a z)

def NoPeer (u : Base) (d t : Data) :=
  right u t = false ∧ u.b.request.key ≠ d.peer.key

def NoSlot (u : Base) (d t : Data) :=
  left u t = false ∧ u.a.request.key ≠ d.slot.key

instance (u : Base) (d t : Data) : Decidable (NoPeer u d t) := by unfold NoPeer; infer_instance
instance (u : Base) (d t : Data) : Decidable (NoSlot u d t) := by unfold NoSlot; infer_instance

variable {h : Host} {u : Base} {d t : Data} {f g : File} {a z : Bool}

theorem admitted_iff (base : Primary h u) (file : Supplied u f d) :
    Admitted u d ↔ u.a.requirement.version = d.slot.key.version := by
  obtain ⟨all,v,_⟩ := AliasLink.scope_inputs base file
  simp only [Admitted,and_iff_right all,v,file.2.1.exports.2.2.1,List.mem_singleton]

theorem commit_eq (base : Primary h u) (file : Supplied u f d) (p : Preload u g t) :
    commit (targets u d t) (requests u d) =
      if NoPeer u d t then ([],some ⟨some u.second,u.b.request⟩)
      else if NoSlot u d t then ([prior u d t (right u t)],some ⟨some u.first,u.a.request⟩)
      else (writes u d t (left u t) (right u t),none) := by
  obtain ⟨_,_,ts,rs,aa,ba,ab,bb,diff⟩ := AliasLink.scope_inputs base file
  obtain ⟨_,_,_,_,cross,other,la,lb,ra,rb⟩ := p.2
  have ne {s v : Key} (a : s.name ≠ v.name) : s ≠ v := fun e => a (congrArg Key.name e)
  have ds := ne file.cross.1
  have dp := ne file.cross.2
  have cs : t.slot.key ≠ u.b.request.key := ne cross
  have cp : t.peer.key ≠ u.a.request.key := ne other
  have sa : t.slot.key ≠ u.symA.key := ne la
  have sb : t.slot.key ≠ u.symB.key := ne lb
  have pa : t.peer.key ≠ u.symA.key := ne ra
  have pb : t.peer.key ≠ u.symB.key := ne rb
  have scope : targets u d t = [⟨t.lib.name,t.slot⟩,⟨t.lib.name,t.peer⟩,
      ⟨u.first,u.symA⟩,⟨u.second,u.symB⟩,⟨u.need,d.slot⟩,⟨u.need,d.peer⟩] := by
    simp [targets,ts,NeededBinding.scope,p.1.2.exports.2.1]
  rw [scope,requests,rs]
  have b := base.fixed
  simp only [commit,pick,matchesKey,cs,cp,sa,sb,pa,pb,aa,ba,ab,bb,ds,dp,b.ka,b.kb,diff,
    if_false,if_true,ne_eq,NoPeer,NoSlot,left,right,writes,prior]
  by_cases x : t.peer.key = u.b.request.key <;>
    by_cases y : d.peer.key = u.b.request.key <;>
    by_cases l : t.slot.key = u.a.request.key <;>
    by_cases r : d.slot.key = u.a.request.key <;>
    simp [x,y,l,r,eq_comm (a := u.b.request.key) (b := d.peer.key),
      eq_comm (a := u.a.request.key) (b := d.slot.key)]

private theorem injective (p : Preload u g t) {i j : Bool} :
    writes u d t a z = writes u d t i j ↔ a = i ∧ z = j := by
  have ne : t.lib.name ≠ u.need := p.2.2.1
  cases a <;> cases z <;> cases i <;> cases j <;>
    simp [writes,prior,ne,Ne.symm ne]

theorem ready_iff (base : Primary h u) (file : Supplied u f d) (p : Preload u g t) :
    Ready u d t a z ↔
      u.a.requirement.version = d.slot.key.version ∧ ¬ NoPeer u d t ∧ ¬ NoSlot u d t ∧
      left u t = a ∧ right u t = z := by
  rw [Ready,admitted_iff base file,← RelayPatch.success_iff,commit_eq base file p]
  by_cases ep : NoPeer u d t <;> by_cases es : NoSlot u d t <;> simp [ep,es,injective p]

theorem peer_iff (base : Primary h u) (file : Supplied u f d) (p : Preload u g t) :
    Stops u d t [] ⟨some u.second,u.b.request⟩ ↔
      u.a.requirement.version = d.slot.key.version ∧ NoPeer u d t := by
  rw [Stops,admitted_iff base file,← RelayPatch.error_iff,commit_eq base file p]
  by_cases ep : NoPeer u d t <;> by_cases es : NoSlot u d t <;> simp [ep,es]

theorem slot_iff (base : Primary h u) (file : Supplied u f d) (p : Preload u g t) :
    (∃ ws, Stops u d t ws ⟨some u.first,u.a.request⟩) ↔
      u.a.requirement.version = d.slot.key.version ∧ ¬ NoPeer u d t ∧ NoSlot u d t := by
  simp only [Stops,admitted_iff base file,← RelayPatch.error_iff,commit_eq base file p]
  by_cases ep : NoPeer u d t <;> by_cases es : NoSlot u d t <;> simp [ep,es,Ne.symm base.fixed.ab]

end AbiLean.OwnerLink
