/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveExecution
import AbiLean.OwnerLocal

/-!
# Checked correspondence for the loader that re-reads metadata

Raw runs have no separation premise. The correspondence theorem needs
a structural check on the selected files. An input outside that check
is left unclassified, never turned into a loader rejection.
-/
namespace AbiLean.LiveCertificate
open AliasFiles (Host Primary Supplied)
open RelayFiles (File)
open OwnerFiles (Preload)
open OwnerPath (Search Chosen)
open OwnerModel (Report)
open OwnerPlacement (Bases Placed)
open LiveInstall (Order)
open PageModel (Mode)
open LiveExecution (Single Dual)
open OwnerLoss (Witness ExitWitness)

inductive Selected (o : Order) (h : Host) (c pre : Option File) (m : Mode) (b : Bases) :
    Report → Prop
  | absent {u} (host : Primary h u) (gone : c = none)
      (valid : ∀ g, pre = some g → ∃ t, Preload u g t)
      (bad : RelayLink.Failure (AliasLink.world u none) .dependency) :
      Selected o h c pre m b ⟨none,.dependency⟩
  | single {u f d r} (host : Primary h u) (found : c = some f) (plain : pre = none)
      (file : Supplied u f d) (run : Single o u d m b r) :
      Selected o h c pre m b r
  | dual {u f g d t r} (host : Primary h u) (found : c = some f) (loaded : pre = some g)
      (file : Supplied u f d) (extra : Preload u g t) (run : Dual o u d t m b r) :
      Selected o h c pre m b r

def Raw (o : Order) (h : Host) (s : Search) (pre : Option File) (m : Mode)
    (b : Bases) (r : Report) :=
  ∃ u c, Primary h u ∧ Chosen s u.need c ∧ Selected o h c pre m b r

def allowed (h : Host) (s : Search) (pre : Option File) :=
  (OwnerModel.demand h).any fun req => LiveRead.guard h (OwnerPath.select s req.need) pre

def Domain (h : Host) (s : Search) (pre : Option File) :=
  OwnerCertificate.Domain h s pre ∧ allowed h s pre = true

def Execution (o : Order) (h : Host) (s : Search) (pre : Option File) (m : Mode)
    (b : Bases) (r : Report) :=
  allowed h s pre = true ∧ Raw o h s pre m b r

def inspect (h : Host) (s : Search) (pre : Option File) (m : Mode) :=
  if allowed h s pre then OwnerSearch.inspect h s pre m else none

variable {h h' : Host} {s t : Search} {c pre post : Option File} {m n : Mode}
  {o i : Order} {a b : Bases} {r v : Report} {x y status : Nat}

theorem selected_iff (placed : Placed b) (ok : LiveRead.guard h c pre = true) :
    OwnerModel.inspect h c pre m = some r ↔ Selected o h c pre m b r := by
  constructor
  · intro hit
    obtain ⟨u,base,files,extras⟩ := OwnerFiles.domain_iff.mpr ⟨_,hit⟩
    cases c with
    | none =>
      cases Option.some.inj ((OwnerCertificate.absent base extras).symm.trans hit)
      exact .absent base rfl extras (AliasLink.dependency_failure base)
    | some f =>
      obtain ⟨d,file⟩ := files f rfl
      cases pre with
      | none =>
        exact .single base rfl rfl file ((LiveExecution.single_iff base file ok placed).mpr hit)
      | some g =>
        obtain ⟨t,p⟩ := extras g rfl
        exact .dual base rfl rfl file p ((LiveExecution.dual_iff base file p ok placed).mpr hit)
  · intro run
    cases run with
    | absent base gone valid =>
      rw [gone]
      exact OwnerCertificate.absent base valid
    | single base found plain file steps =>
      subst c pre
      exact (LiveExecution.single_iff base file ok placed).mp steps
    | dual base found loaded file p steps =>
      subst c pre
      exact (LiveExecution.dual_iff base file p ok placed).mp steps

theorem chosen {u : AliasFiles.Base} (base : Primary h u) (hit : Chosen s u.need c) :
    allowed h s pre = LiveRead.guard h c pre := by
  rw [allowed,OwnerModel.demand,AliasFiles.parseBase_iff.mpr base]
  change LiveRead.guard h (OwnerPath.select s u.need) pre = _
  rw [OwnerPath.select_iff.mpr hit]

theorem raw_iff (placed : Placed b) (ok : allowed h s pre = true) :
    OwnerSearch.inspect h s pre m = some r ↔ Raw o h s pre m b r := by
  rw [OwnerSearch.inspect_iff]
  constructor
  · rintro ⟨u,c,base,pick,hit⟩
    exact ⟨u,c,base,pick,(selected_iff placed ((chosen base pick).symm.trans ok)).mp hit⟩
  · rintro ⟨u,c,base,pick,hit⟩
    exact ⟨u,c,base,pick,(selected_iff placed ((chosen base pick).symm.trans ok)).mpr hit⟩

theorem projection (placed : Placed b) :
    inspect h s pre m = some r ↔ Execution o h s pre m b r := by
  unfold inspect Execution
  split
  · rename_i ok
    rw [raw_iff placed ok,and_iff_right ok]
  · rename_i no
    simp [no]

theorem snapshot (placed : Placed b) (ok : allowed h s pre = true) :
    Execution o h s pre m b r ↔ OwnerCertificate.Execution h s pre m b r := by
  rw [← projection placed,← OwnerCertificate.projection placed,inspect,if_pos ok]

theorem coverage (placed : Placed b) (o : Order) (m : Mode) :
    Domain h s pre ↔
      ∃ r, Execution o h s pre m b r ∧ ∀ v, Execution o h s pre m b v → r = v := by
  constructor
  · rintro ⟨dom,ok⟩
    simp only [snapshot placed ok]
    exact (OwnerCertificate.coverage placed m).mp dom
  · rintro ⟨r,run,unique⟩
    have ok := run.1
    refine ⟨(OwnerCertificate.coverage placed m).mpr ⟨r,(snapshot placed ok).mp run,?_⟩,ok⟩
    exact fun v hit => unique v ((snapshot placed ok).mpr hit)

theorem invariant (p : Placed a) (q : Placed b) :
    Execution i h s pre m a r ↔ Execution o h s pre m b r := by
  rw [← projection p,← projection q]

def Runs (o : Order) (h : Host) (s : Search) (pre : Option File) (b : Bases) :
    List Mode → List Report → Prop
  | [],[] => True
  | m :: ms,r :: rs => Execution o h s pre m b r ∧ Runs o h s pre b ms rs
  | _,_ => False

theorem rows (placed : Placed b) (ok : allowed h s pre = true)
    (ms : List Mode) (rs : List Report) :
    Runs o h s pre b ms rs ↔ OwnerCertificate.Runs h s pre b ms rs := by
  induction ms generalizing rs with
  | nil => cases rs <;> rfl
  | cons m ms ih =>
    cases rs with
    | nil => rfl
    | cons r rs => rw [Runs,OwnerCertificate.Runs,snapshot placed ok,ih]

theorem pair_loss (p : Placed a) (q : Placed b) (o : Order)
    (old : Execution i h s pre n a r) (returned : r.event = .returned x y status)
    (dom : Domain h' t post) :
    (¬ ∃ v, Execution o h' t post m b v ∧ v.event = .returned x y status) ↔
      ∃ k ∈ AliasContract.catalog, Witness h' t post m x y k ∧
        ∀ l, Witness h' t post m x y l → k = l := by
  simp only [snapshot q dom.2]
  exact OwnerLoss.pair_loss p q ((snapshot p old.1).mp old) returned dom.1

theorem exit_loss (p : Placed a) (q : Placed b) (o : Order)
    (old : Execution i h s pre n a r) (returned : r.event = .returned x y status)
    (dom : Domain h' t post) :
    (¬ ∃ v z w, Execution o h' t post m b v ∧ v.event = .returned z w status) ↔
      ∃ k ∈ AliasExit.catalog, ExitWitness h' t post m x y k ∧
        ∀ l, ExitWitness h' t post m x y l → k = l := by
  simp only [snapshot q dom.2]
  exact OwnerLoss.exit_loss p q ((snapshot p old.1).mp old) returned dom.1

end AbiLean.LiveCertificate
