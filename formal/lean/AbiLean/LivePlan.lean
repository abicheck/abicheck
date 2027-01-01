/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveLoop
import AbiLean.OwnerCertificate

/-!
# Plans from the current version and symbol tables

Version admission precedes all stores. The required provider is
relocated first. The two readers precede the optional earlier lookup
provider in the observed relocation order. A lookup refusal retains
the first two stores and a possible right-reader GLOB_DAT. File selection and the absent-dependency case precede this
stage. The two normal forms below require a supplied owner.
-/
namespace AbiLean.LivePlan
open AliasFiles (Base Data Host Primary Supplied)
open OwnerFiles (Preload)
open OwnerPlacement (Bases)
open RelayFiles (File)
open DataPlan (Patch)
open LiveLoop (Tape)

inductive Status where
  | version
  | missingPeer
  | missingSlot
  | ready (a z : Bool)
  deriving Repr, DecidableEq

def relative (d : Data) (bias : Nat) : List Patch :=
  [⟨bias+d.slot.value,bias+d.p⟩,⟨bias+d.peer.value,bias+d.q⟩]

/-- A dependency error is unreachable with a supplied owner by
`AliasLink.report`. Either pre-relocation rejection leaves the tape empty. -/
def single (u : Base) (d : Data) (b : Bases) : Tape Status :=
  match RelayLink.link (AliasLink.world u (some d)) (AliasLink.schedule u) with
  | .dependency _ | .version _ => ⟨[],.version⟩
  | .symbol prior _ =>
    ⟨relative d b.owner ++ prior.map (AliasPlacement.relocate u b.toBases),
     if prior.isEmpty then .missingPeer else .missingSlot⟩
  | .ready ws =>
    ⟨relative d b.owner ++ ws.map (AliasPlacement.relocate u b.toBases),.ready false false⟩

/- The physical plan groups the relative writes together. In the
observed object order the second pair follows both GLOB_DATs. -/
def interleave : List Patch → List Patch
  | a :: b :: c :: d :: e :: f :: rest => a :: b :: e :: f :: c :: d :: rest
  | xs => xs

theorem interleave_perm (xs : List Patch) : (interleave xs).Perm xs := by
  match xs with
  | a :: b :: c :: d :: e :: f :: rest =>
    have swap : ([e,f] ++ [c,d]).Perm ([c,d] ++ [e,f]) := List.perm_append_comm
    exact .cons a (.cons b (swap.append_right rest))
  | [] | [_] | [_,_] | [_,_,_] | [_,_,_,_] | [_,_,_,_,_] => exact .refl _

def dual (u : Base) (d t : Data) (b : Bases) : Tape Status :=
  if RelayLink.versionError (AliasLink.world u (some d)) ≠ none then ⟨[],.version⟩
  else
    let rel := relative d b.owner ++ relative t b.extra
    match RelayPatch.commit (OwnerLink.targets u d t) (OwnerLink.requests u d) with
    | (prior,some _) =>
      ⟨relative d b.owner ++ prior.map (OwnerInstall.relocate u t b),
       if prior.isEmpty then .missingPeer else .missingSlot⟩
    | (ws,none) =>
      ⟨interleave (rel ++ ws.map (OwnerInstall.relocate u t b)),
       .ready (OwnerLink.left u t) (OwnerLink.right u t)⟩

variable {h : Host} {u : Base} {d t : Data} {f g : File}

theorem relative_ok (provider : AliasTables.Provider d) (bias : Nat) :
    OwnerInstall.Relative d bias (relative d bias) := by
  rw [OwnerInstall.relative_iff provider,relative,provider.slots.1,provider.slots.2.1]

private theorem single_writes (base : Primary h u) (file : Supplied u f d) (b : Bases) :
    relative d b.owner ++ (AliasLink.writes u d).map (AliasPlacement.relocate u b.toBases) =
      AliasPlacement.patches u d b.toBases := by
  have fixed := base.fixed
  simp [relative,AliasLink.writes,AliasLink.prior,AliasPlacement.relocate,AliasPlacement.bias,
    RelayAddress.physical,RelayAddress.base,RelayPatch.Write.slot,RelayPatch.Request.slot,
    NeededBinding.address,fixed.ca,fixed.cb,Ne.symm fixed.ab,AliasPlacement.patches,
    file.slots.1,file.slots.2]

theorem single_eq (base : Primary h u) (file : Supplied u f d) (b : Bases) :
    single u d b =
      if u.a.requirement.version ∉ d.lib.versions then ⟨[],.version⟩
      else if u.b.request.key ≠ d.peer.key then
        ⟨(AliasPlacement.patches u d b.toBases).take 2,.missingPeer⟩
      else if u.a.request.key ≠ d.slot.key then
        ⟨(AliasPlacement.patches u d b.toBases).take 3,.missingSlot⟩
      else ⟨AliasPlacement.patches u d b.toBases,.ready false false⟩ := by
  have all := single_writes base file b
  rw [single,AliasLink.report base file,← all]
  by_cases bad : u.a.requirement.version ∉ d.lib.versions
  · simp only [if_pos bad]
  simp only [if_neg bad]
  by_cases peer : u.b.request.key ≠ d.peer.key
  · rw [if_pos peer,if_pos peer]
    rfl
  rw [if_neg peer,if_neg peer]
  by_cases slot : u.a.request.key ≠ d.slot.key
  · rw [if_pos slot,if_pos slot]
    rfl
  · rw [if_neg slot,if_neg slot]

private theorem dual_writes (base : Primary h u) (file : Supplied u f d)
    (pre : Preload u g t) (b : Bases) (a z : Bool) :
    relative d b.owner ++ relative t b.extra ++
      (OwnerLink.writes u d t a z).map (OwnerInstall.relocate u t b) =
      OwnerPlacement.patches u d t a z b := by
  have fixed := base.fixed
  have need : u.need ≠ t.lib.name := Ne.symm pre.2.2.1
  have ta : t.lib.name ≠ u.first := pre.2.2.2.1
  have tb : t.lib.name ≠ u.second := pre.2.2.2.2.1
  cases a <;> cases z <;>
    simp [relative,OwnerLink.writes,OwnerLink.prior,OwnerInstall.relocate,OwnerInstall.bias,
      RelayAddress.physical,RelayAddress.base,RelayPatch.Write.slot,RelayPatch.Request.slot,
      NeededBinding.address,fixed.ca,fixed.cb,Ne.symm fixed.ab,OwnerPlacement.patches,
      OwnerPlacement.origin,file.slots.1,file.slots.2,ta,tb,need,
      pre.1.2.slots.1,pre.1.2.slots.2.1]

theorem dual_eq (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t) (b : Bases) :
    dual u d t b =
      if u.a.requirement.version ≠ d.slot.key.version then ⟨[],.version⟩
      else if OwnerLink.NoPeer u d t then
        ⟨(interleave (OwnerPlacement.patches u d t (OwnerLink.left u t) (OwnerLink.right u t) b)).take 2,
          .missingPeer⟩
      else if OwnerLink.NoSlot u d t then
        ⟨(interleave (OwnerPlacement.patches u d t (OwnerLink.left u t) (OwnerLink.right u t) b)).take 3,
          .missingSlot⟩
      else ⟨interleave (OwnerPlacement.patches u d t (OwnerLink.left u t) (OwnerLink.right u t) b),
          .ready (OwnerLink.left u t) (OwnerLink.right u t)⟩ := by
  have ver : RelayLink.versionError (AliasLink.world u (some d)) = none ↔
      u.a.requirement.version = d.slot.key.version := by
    rw [RelayLink.versions_iff,(AliasLink.scope_inputs base file).2.1,
      file.2.1.exports.2.2.1,List.mem_singleton]
  have all := dual_writes base file pre b (OwnerLink.left u t) (OwnerLink.right u t)
  rw [dual,OwnerLink.commit_eq base file pre,← all]
  simp only [ne_eq,ver]
  split
  · rfl
  by_cases peer : OwnerLink.NoPeer u d t
  · rw [if_pos peer,if_pos peer]
    rfl
  rw [if_neg peer,if_neg peer]
  by_cases slot : OwnerLink.NoSlot u d t
  · rw [if_pos slot,if_pos slot]
    rfl
  · rw [if_neg slot,if_neg slot]

theorem single_prefix (base : Primary h u) (file : Supplied u f d) (b : Bases) :
    (single u d b).writes <+: AliasPlacement.patches u d b.toBases := by
  rw [single_eq base file]
  split
  · exact List.nil_prefix
  split
  · exact List.take_prefix _ _
  split
  · exact List.take_prefix _ _
  · exact List.prefix_rfl

theorem dual_prefix (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (b : Bases) : (dual u d t b).writes <+:
      interleave (OwnerPlacement.patches u d t (OwnerLink.left u t) (OwnerLink.right u t) b) := by
  rw [dual_eq base file pre]
  split
  · exact List.nil_prefix
  split
  · exact List.take_prefix _ _
  split
  · exact List.take_prefix _ _
  · exact List.prefix_rfl

theorem single_sub (base : Primary h u) (file : Supplied u f d) (b : Bases) :
    (single u d b).writes ⊆ AliasPlacement.patches u d b.toBases :=
  (single_prefix base file b).subset

theorem dual_sub (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (b : Bases) : (dual u d t b).writes ⊆
      OwnerPlacement.patches u d t (OwnerLink.left u t) (OwnerLink.right u t) b :=
  fun _ hit => (interleave_perm _).mem_iff.mp ((dual_prefix base file pre b).subset hit)

end AbiLean.LivePlan
