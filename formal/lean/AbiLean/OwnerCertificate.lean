/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerSingle
import AbiLean.OwnerDual
import AbiLean.OwnerSearch

/-!
# The search-to-execution certificate

The filesystem may contain arbitrary bytes, even unsupported files
behind the first match. Only the selected file and the optional provider
must satisfy their grammar. A missing required file is a load failure.
The second address range is reserved but unused when there is no preload.
-/
namespace AbiLean.OwnerCertificate
open OwnerFiles (Preload)
open OwnerModel (Report)
open OwnerPlacement (Bases Placed)
open AliasFiles (Base Host Data Primary Supplied)
open OwnerPath (Chosen Search)
open RelayFiles (File)
open PageModel (Mode)

inductive Selected (h : Host) (c pre : Option File) (m : Mode) (b : Bases) : Report → Prop
  | absent {u} (host : Primary h u) (gone : c = none)
      (valid : ∀ g, pre = some g → ∃ t, Preload u g t)
      (fail : RelayLink.Failure (AliasLink.world u none) .dependency) :
      Selected h c pre m b ⟨none,.dependency⟩
  | single {u f d e} (host : Primary h u) (found : c = some f) (plain : pre = none)
      (file : Supplied u f d) (run : AliasCertificate.Execution h c m b.toBases e) :
      Selected h c pre m b (OwnerSingle.attach d e)
  | dual {u f g d t r} (host : Primary h u) (found : c = some f) (loaded : pre = some g)
      (file : Supplied u f d) (extra : Preload u g t) (run : OwnerDual.Dual u d t b m r) :
      Selected h c pre m b r

def Execution (h : Host) (s : Search) (pre : Option File) (m : Mode) (b : Bases) (r : Report) :=
  ∃ u c, Primary h u ∧ Chosen s u.need c ∧ Selected h c pre m b r

def Domain (h : Host) (s : Search) (pre : Option File) :=
  ∃ u c, Primary h u ∧ Chosen s u.need c ∧ OwnerFiles.Domain h c pre

variable {h : Host} {s : Search} {u : Base} {c pre : Option File}
  {b : Bases} {m : Mode} {r v : Report}

theorem absent (base : Primary h u) (ok : ∀ g, pre = some g → ∃ t, Preload u g t) :
    OwnerModel.inspect h none pre m = some ⟨none,.dependency⟩ := by
  have req := OwnerFiles.demand_iff.mpr ⟨_,base,rfl⟩
  cases pre with
  | none => simp [OwnerModel.inspect,bind,req,OwnerModel.offerOpt,OwnerModel.evaluate]
  | some g =>
    obtain ⟨_,p⟩ := ok g rfl
    obtain ⟨_,_,w⟩ := p.1.total
    simp [OwnerModel.inspect,bind,req,OwnerModel.offerOpt,OwnerFiles.projected p.1 w,
      OwnerModel.evaluate,if_pos (OwnerFiles.earlier p)]

theorem selected_iff (placed : Placed b) :
    OwnerModel.inspect h c pre m = some r ↔ Selected h c pre m b r := by
  constructor
  · intro hit
    obtain ⟨u,base,files,extras⟩ := OwnerFiles.domain_iff.mpr ⟨_,hit⟩
    cases c with
    | none =>
      cases Option.some.inj ((absent base extras).symm.trans hit)
      exact .absent base rfl extras (AliasLink.dependency_failure base)
    | some f =>
      obtain ⟨d,file⟩ := files f rfl
      cases pre with
      | none =>
        obtain ⟨e,run,rfl⟩ := (OwnerSingle.single_iff base file placed.1).mp hit
        exact .single base rfl rfl file run
      | some g =>
        obtain ⟨t,p⟩ := extras g rfl
        exact .dual base rfl rfl file p ((OwnerDual.inspect_iff base file p placed).mp hit)
  · intro run
    cases run with
    | absent base gone ok =>
      rw [gone]
      exact absent base ok
    | single base found plain file hit =>
      subst c pre
      exact (OwnerSingle.single_iff base file placed.1).mpr ⟨_,hit,rfl⟩
    | dual base found loaded file extra hit =>
      subst c pre
      exact (OwnerDual.inspect_iff base file extra placed).mpr hit

theorem projection (placed : Placed b) :
    OwnerSearch.inspect h s pre m = some r ↔ Execution h s pre m b r := by
  simp only [OwnerSearch.inspect_iff,Execution,selected_iff placed]

theorem Execution.unique (placed : Placed b)
    (a : Execution h s pre m b r) (c : Execution h s pre m b v) : r = v :=
  Option.some.inj (((projection placed).mpr a).symm.trans ((projection placed).mpr c))

theorem coverage (placed : Placed b) (m : Mode) :
    Domain h s pre ↔ ∃ r, Execution h s pre m b r ∧ ∀ v, Execution h s pre m b v → r = v := by
  constructor
  · rintro ⟨u,c,base,pick,ok⟩
    obtain ⟨_,hit⟩ := (OwnerFiles.domain_iff (m := m)).mp ok
    have obs := (projection placed).mp (OwnerSearch.inspect_iff.mpr ⟨_,_,base,pick,hit⟩)
    exact ⟨_,obs,fun _ => Execution.unique placed obs⟩
  · rintro ⟨_,⟨_,_,base,pick,run⟩,_⟩
    exact ⟨_,_,base,pick,OwnerFiles.domain_iff.mpr ⟨_,(selected_iff placed).mpr run⟩⟩

theorem placement (p : Placed b) {b' : Bases} (q : Placed b') :
    Execution h s pre m b r ↔ Execution h s pre m b' r := by
  rw [← projection p,← projection q]

def Runs (h : Host) (s : Search) (pre : Option File) (b : Bases) : List Mode → List Report → Prop
  | [],[] => True
  | m :: ms,r :: rs => Execution h s pre m b r ∧ Runs h s pre b ms rs
  | _,_ => False

/-- Check a complete row under the same directory order and preload,
including all duplicates and the order of the requested modes. -/
theorem row_iff (placed : Placed b) (ms : List Mode) (rs : List Report) :
    OwnerSearch.row h s pre ms = rs.map some ↔
      Runs h s pre b ms rs := by
  induction ms generalizing rs with
  | nil => cases rs <;> simp [OwnerSearch.row,Runs]
  | cons m ms ih =>
    cases rs with
    | nil => simp [OwnerSearch.row,Runs]
    | cons r rs =>
      change OwnerSearch.inspect h s pre m :: OwnerSearch.row h s pre ms =
        some r :: rs.map some ↔ _
      rw [List.cons.injEq,projection placed,ih]
      rfl

end AbiLean.OwnerCertificate
