/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseRefinement

/-!
# Whole-deployment alternatives for the same frozen client

An environment chooses a complete configuration. Neither the two
calls nor separate components of the result are chosen independently.
A set of allowed deployments may be infinite. A missing old possibility
has a universal obligation, whereas loss of a guarantee has one bad
deployment as a witness.
-/
namespace AbiLean.PhaseChoices
open PhaseCertificate (Execution)
open AliasFiles (Host)
open OwnerModel (Report)
open PhaseCheck (Policy)
open LiveInstall (Order)
open RelayFiles (File)

structure Choice where
  search : OwnerPath.Search
  pre : Option File
  mode : PageModel.Mode
  bases : OwnerPlacement.Bases
  debug : Nat
  order : Order
  policy : Policy

def Legal (h : Host) (a : Choice) :=
  OwnerPlacement.Placed a.bases ∧ PhaseScope.Domain h a.search a.pre a.bases a.debug

def Run (h : Host) (a : Choice) :=
  Execution a.order a.policy h a.search a.pre a.mode a.bases a.debug

def Admitted (h : Host) (choices : Choice → Prop) :=
  (∃ a, choices a) ∧ ∀ a, choices a → Legal h a

/-- A return contract retains both words and the exit status together. -/
def Keeps (h : Host) (a : Choice) (x y status : Nat) :=
  ∃ r, Run h a r ∧ r.event = .returned x y status

def May (h : Host) (choices : Choice → Prop) (x y status : Nat) :=
  ∃ a, choices a ∧ Keeps h a x y status

def Must (h : Host) (choices : Choice → Prop) (x y status : Nat) :=
  ∀ a, choices a → ∀ r, Run h a r → r.event = .returned x y status

def Loses (h : Host) (a : Choice) (x y : Nat) :=
  ∃ k ∈ AliasContract.catalog, OwnerLoss.Witness h a.search a.pre a.mode x y k ∧
    ∀ l, OwnerLoss.Witness h a.search a.pre a.mode x y l → k = l

variable {h : Host} {a c : Choice} {old new : Choice → Prop}
  {x y status : Nat}

theorem total (ok : Legal h a) : ∃ r, Run h a r ∧ ∀ u, Run h a u → r = u := by
  obtain ⟨t,r,observed,only⟩ :=
    (PhaseCertificate.coverage ok.1 a.order a.policy a.mode).mp ok.2
  refine ⟨r,⟨t,observed⟩,?_⟩
  rintro u ⟨w,obs⟩
  exact (only w u obs).2

theorem alternative_traces (ok : Admitted h new) (tr : LiveTrace.Trace) (r : Report) :
    (∃ a, new a ∧ LiveTrace.Observed a.order h a.search a.pre a.mode a.bases tr r) ↔
      ∃ a t, new a ∧ PhaseCertificate.Observed a.order a.policy h a.search a.pre
        a.mode a.bases a.debug t r ∧ PhaseRefinement.erase t = tr := by
  constructor
  · rintro ⟨a,allowed,obs⟩
    have good := ok.2 a allowed
    obtain ⟨t,run,erase⟩ := (PhaseRefinement.erase_iff good.1 good.2 a.policy).mp obs
    exact ⟨a,t,allowed,run,erase⟩
  · rintro ⟨a,t,allowed,run,rfl⟩
    exact ⟨a,allowed,PhaseRefinement.project (ok.2 a allowed).1 run⟩

theorem must_iff (ok : Admitted h new) :
    Must h new x y status ↔ ∀ a, new a → Keeps h a x y status := by
  constructor
  · intro all a mem
    obtain ⟨r,run,_⟩ := total (ok.2 a mem)
    exact ⟨_,run,all a mem r run⟩
  · intro all a mem r run
    obtain ⟨u,other,ans⟩ := all a mem
    obtain ⟨_,_,only⟩ := total (ok.2 a mem)
    rw [← only r run,only u other,ans]

theorem nonempty (ok : Admitted h old) (kept : Must h old x y status) :
    May h old x y status :=
  let ⟨a,mem⟩ := ok.1
  ⟨a,mem,(must_iff ok).mp kept a mem⟩

theorem local_loss (before : Admitted h old) (previous : May h old x y status)
    (after : Legal h c) :
    ¬ Keeps h c x y status ↔ Loses h c x y := by
  obtain ⟨a,mem,r,run,event⟩ := previous
  exact PhaseCertificate.pair_loss (before.2 a mem).1 after.1 c.order c.policy run event after.2

theorem loss_of_guarantee (before : Admitted h old) (previous : Must h old x y status)
    (after : Admitted h new) :
    ¬ Must h new x y status ↔ ∃ a, new a ∧ Loses h a x y := by
  rw [must_iff after]
  constructor
  · intro bad
    obtain ⟨a,fail⟩ := Classical.not_forall.mp bad
    obtain ⟨mem,missing⟩ := Classical.not_imp.mp fail
    exact ⟨a,mem,(local_loss before (nonempty before previous) (after.2 a mem)).mp missing⟩
  · rintro ⟨a,mem,loss⟩ all
    exact (local_loss before (nonempty before previous) (after.2 a mem)).mpr loss (all a mem)

theorem loss_of_possibility (before : Admitted h old) (previous : May h old x y status)
    (after : Admitted h new) :
    ¬ May h new x y status ↔ ∀ a, new a → Loses h a x y := by
  constructor
  · intro missing a mem
    exact (local_loss before previous (after.2 a mem)).mp fun keep => missing ⟨a,mem,keep⟩
  · rintro all ⟨a,mem,keep⟩
    exact (local_loss before previous (after.2 a mem)).mpr (all a mem) keep

end AbiLean.PhaseChoices
