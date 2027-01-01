/- SPDX-License-Identifier: Apache-2.0 -/
import SealClosed
import AbiLean.SealMismatch

/-! A contract on startup events has its own notion of regression.
Witnesses are read off the first unequal events of the two histories.
Changing an unused preload can change these events without changing
the full client report. -/
namespace AbiLean.SealSharp
open SealAtlas (Kind classify encode)
open SealMismatch
open SealCertificate
open SealScript (Mark)
open SealProjection (Seen Deployment)
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open RelayFiles (File)
open PageModel (Mode normal)
open PhaseCheck (Policy)
open AliasWitness (host)

variable {h : Host} {s t : Search} {pre post : Option File} {b c : Bases}
    {z w x y status : Nat} {v j : Policy} {m n : Mode} {r u : Report}
    {old new : List Mark}

theorem character (p : Placed b) (a : Observed v h s pre b z m old r)
    (ret : r.event = .returned x y status) : ∃ k, Ready k ∧ old = encode k := by
  rcases SealContract.success p a ret with ⟨_,eq⟩|⟨_,l,r,eq⟩
  · exact ⟨.single,trivial,eq⟩
  · exact ⟨.dual l r,trivial,eq⟩

theorem changed (p : Placed b) (q : Placed c)
    (a : Observed v h s pre b z m old r) (ret : r.event = .returned x y status)
    (d : Observed j h t post c w n new u) :
    old ≠ new ↔ ∃ k ∈ catalog, Witness old new k ∧
      ∀ l, Witness old new l → k = l := by
  obtain ⟨k,good,rfl⟩ := character p a ret
  obtain ⟨l,_,rfl⟩ := List.mem_map.mp (SealProjection.upper q d)
  exact loss good

theorem necessary (placed : Placed b) (debug : z < 2^64) (v : Policy)
    {ls : List Cause}
    (full : ∀ s pre new r, Observed v host s pre b z normal new r →
      encode .single ≠ new → ∃ k ∈ ls, Witness (encode .single) new k) :
    7 ≤ ls.length := by
  rw [← size.1]
  apply FiniteViews.cardinality size.2
  intro k _
  obtain ⟨s,pre,r,obs⟩ := SealClosed.attain placed debug v normal (exampleKind k)
  obtain ⟨l,mem,other⟩ := full s pre _ r obs (attain k).ne
  exact (unique (attain k) other).symm ▸ mem

/-- Every list of concrete deployments witnessing all ten sequences
has at least ten members, even with arbitrary policies and placements. -/
theorem inputs_lower (placed : Placed b) (debug : z < 2^64) {ds : List Deployment}
    (full : ∀ ev, FiniteViews.Views (Seen host) (fun _ => True) ev →
      FiniteViews.Views (Seen host) (· ∈ ds) ev) : 10 ≤ ds.length := by
  let f := fun d : Deployment => match SealDomain.parse host d.search d.prior d.bases d.debug with
    | none => []
    | some i => encode (classify i)
  have all : ∀ ev ∈ SealProjection.patterns, ev ∈ ds.map f := by
    intro ev mem
    obtain ⟨s,pre,r,obs⟩ :=
      (SealClosed.realized_iff placed debug PhaseCheck.ordinary normal).mp mem
    obtain ⟨d,member,p,u,hit⟩ := full ev
      ⟨⟨s,pre,b,z,normal,PhaseCheck.ordinary⟩,trivial,placed,r,obs⟩
    obtain ⟨i,sel,pages⟩ := SealContract.domain ⟨_,hit⟩
    have parsed := SealDomain.parse_iff.mpr ⟨sel,pages⟩
    apply List.mem_map.mpr
    exact ⟨d,member,by simpa only [f,parsed] using
      ((SealProjection.parses p parsed).mp hit).1.symm⟩
  have bound := FiniteViews.cardinality SealProjection.ten.2 all
  rwa [SealProjection.ten.1,List.length_map] at bound

private def same : Report :=
  ⟨some ⟨false,false,12284,12288⟩,.returned 7 11 123⟩

/-- The same required library can be used with or without an earlier
provider that exports neither requested symbol. -/
theorem unchanged (placed : Placed b) (debug : z < 2^64) (v : Policy) :
    let path := OwnerWitness.dirs .disjoint .equal
    Observed v host path none b z normal (encode .single) same ∧
    Observed v host path (OwnerWitness.file .beforeNeither) b z normal
      (encode (.dual false false)) same ∧
    Witness (encode .single) (encode (.dual false false)) .extra := by
  have old := SealExamples.pinned placed debug (a := .disjoint) (l := .equal)
    (t := .absent) (rs := OwnerWitness.reversedRow)
    (List.mem_of_getElem? (n := 3) rfl)
  have later := SealExamples.pinned placed debug (a := .disjoint) (l := .equal)
    (t := .beforeNeither) (rs := OwnerWitness.ignoredRow)
    (List.mem_of_getElem? (n := 14) rfl)
  obtain ⟨_,p,ep⟩ := old
  obtain ⟨_,q,eq⟩ := later
  refine ⟨(SealProjection.parses placed p).mpr ⟨?_,?_⟩,
    (SealProjection.parses placed q).mpr ⟨?_,?_⟩,attain .extra⟩
  · rw [ep]; rfl
  · exact (OwnerWitness.reduce .disjoint .equal .absent normal).trans (by decide +kernel)
  · rw [eq]; rfl
  · exact (OwnerWitness.reduce .disjoint .equal .beforeNeither normal).trans (by decide +kernel)

end AbiLean.SealSharp
