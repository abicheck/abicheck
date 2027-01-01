/- SPDX-License-Identifier: Apache-2.0 -/
import DiscoverPinned
import AbiLean.DiscoverMemory

/-!
# What the two-directory view of a discovered deployment can show

The lower bound is at the level of prepared plans and loader semantics.
Realizing a view does not assume the existence of a Linux trace.
Conversely, a matching strace and stderr pair gives a model execution
with the same view, and, after successful discovery, the same initial
DSO bytes on every load segment.
-/
namespace AbiLean.DiscoverClosed
open DiscoverKinds (View observe catalog)
open DiscoverFormat (Context need)
open DiscoverPlan (Discovery)
open DiscoverCheck (Certified)
open DiscoverTranscript (Evidence)
open DiscoverPinned (need_eq)
open AliasWitness (host)
open AliasFiles (Host Primary)
open OwnerWitness (request dirs file)
open OwnerPlacement (Bases Placed)
open OwnerPath (Search)
open OwnerModel (Report)
open PhaseCheck (Policy)
open RelayFiles (File)

set_option maxRecDepth 60000
set_option maxHeartbeats 3000000

def Realized (v : Policy) (c : Context) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (w : View) (r : Report) :=
  (∃ p, Discovery c h s pre b p) ∧ (∃ u, Primary h u ∧ SealNames.Matches u) ∧
    SealNames.named (c.names s) s pre = true ∧ Placed b ∧
    w.1 = DiscoverSearch.winner s need ∧ w.2.1 = pre.isSome ∧
    SealCertificate.Observed v h s pre b z PageModel.normal (SealAtlas.encode w.2.2) r

variable {v : Policy} {c : Context} {h : Host} {s : Search} {pre : Option File}
  {b : Bases} {z : Nat} {w : View} {r : Report} {e : Evidence}

theorem upper (ok : Realized v c h s pre b z w r) : w ∈ catalog := by
  obtain ⟨⟨_,_,order,_⟩,⟨u,main,names⟩,_,placed,dir,early,obs⟩ := ok
  obtain ⟨_,run,_⟩ := id obs
  obtain ⟨⟨i,parsed,_⟩,_⟩ := (SealCertificate.run_iff placed).mp run
  have eq := SealAtlas.distinct.mp ((SealProjection.parses placed parsed).mp obs).1
  have hit := DiscoverKinds.upper main order parsed
  have key : u.need = need := names.2.2.1
  rw [key,observe,← dir,← early,← eq] at hit
  exact hit

theorem accept (ok : Certified v c h s pre b z e r) :
    ∃ w ∈ catalog, Realized v c h s pre b z w r ∧
      e.tokens = (SealAtlas.encode w.2.2).map (SealReceipt.render b) := by
  obtain ⟨placed,i,parsed,tokens,result⟩ := ok.projection
  obtain ⟨p,discovery,valid,named,_⟩ := ok
  have model : Realized v c h s pre b z (observe s need pre i) r :=
    ⟨⟨p,discovery⟩,valid,named,placed,rfl,rfl,(SealProjection.parses placed parsed).mpr ⟨rfl,result⟩⟩
  exact ⟨_,upper model,model,tokens⟩

/-- The comparison with the relocation machine concerns all load
bytes of each selected DSO. A missing transitive dependency leaves
no complete input for that machine. -/
theorem memory (ok : Certified v c h s pre b z e r) {x : PhaseData.Inputs}
    (selected : PhaseFiles.Selected h s pre b z (some x)) :
    ∃ ms t, DiscoverImages.Images h s pre ms ∧ DiscoverStrace.Trace b r.event e.trace t ∧
      DiscoverTape.Matches t (DiscoverPlan.render c s b ms (DiscoverSearch.attempts s need)) ∧
      DiscoverMemory.Agreement (DiscoverMemory.memory h s pre ms b) x b := by
  obtain ⟨_,⟨_,_,ms,rows,images,attempts,rfl⟩,⟨u,main,keys⟩,_,placed,_,t,_,_,trace,_,joint,_⟩ := ok
  cases DiscoverSearch.attempts_iff.mpr attempts
  exact ⟨ms,t,images,trace,joint,DiscoverMemory.linked images main keys selected placed⟩

def exampleContext (pre : Option File) : Context :=
  ⟨"/tmp/test","suite",false,if pre.isSome then "prior" else "-",1⟩

private theorem extra_name {t : OwnerWitness.Id} {i : Option PhaseData.Inputs}
    (parsed : SealDomain.parse host s (file t) b z = some i)
    {g : File} (given : file t = some g) : g.1 = SealNames.bytes "libbefore.so.1" := by
  have only : g.1 = request.need ∨ g.1 = SealNames.bytes "libbefore.so.1" := by
    cases t <;> cases given <;> decide +kernel
  refine only.resolve_left ?_
  obtain ⟨sel,_⟩ := SealDomain.parse_iff.mp parsed
  have other {u t} (primary : Primary host u) (earlier : OwnerFiles.Preload u g t) :
      g.1 ≠ request.need := by
    have eq := Option.some.inj ((OwnerFiles.demand_iff.mpr ⟨_,primary,rfl⟩).symm.trans
      OwnerWitness.client)
    rw [← eq]
    intro same
    exact earlier.2.2.1 (earlier.2.1.symm.trans same)
  cases sel with
  | absent main _ valid =>
    obtain ⟨_,prior⟩ := valid g given
    exact other main prior
  | single _ _ plain _ _ => cases plain.symm.trans given
  | dual main _ early _ prior _ =>
    cases Option.some.inj (early.symm.trans given)
    exact other main prior

private theorem check_names {t : OwnerWitness.Id} {i : Option PhaseData.Inputs}
    (parsed : SealDomain.parse host s (file t) b z = some i) :
    SealNames.named ((exampleContext (file t)).names s) s (file t) = true := by
  have valid := fun {f} => extra_name parsed (g := f)
  generalize file t = prior at valid ⊢
  unfold SealNames.named Context.names
  change (_ && (if (OwnerPath.select s need).isSome then _ else _) && _) = true
  cases sel : OwnerPath.select s need with
  | none =>
    rw [DiscoverSearch.winner_none.mpr (OwnerPath.select_iff.mp sel)]
    cases prior with
    | none => decide +kernel
    | some f =>
       simp [valid rfl,exampleContext,Context.extra]
       decide +kernel
  | some f =>
    have win : DiscoverSearch.winner s need ≠ none := by
      rw [Ne,DiscoverSearch.winner_none,← OwnerPath.select_iff,sel]
      simp
    obtain ⟨d,eq⟩ := Option.ne_none_iff_exists'.mp win
    rw [eq]
    cases prior with
    | none =>
      cases d <;> simp [Context.dir,exampleContext,Context.extra] <;> decide +kernel
    | some g =>
      cases d <;> simp [valid rfl,Context.dir,exampleContext,Context.extra] <;> decide +kernel


theorem exact_iff (placed : Placed b) (debug : z < 2^64) (v : Policy) :
    w ∈ catalog ↔ ∃ c s pre r, Realized v c host s pre b z w r := by
  constructor
  · intro mem
    obtain ⟨a,l,t,j,i,hit,parsed,rfl⟩ := DiscoverKinds.lower mem placed debug
    obtain ⟨ms,images⟩ := DiscoverPinned.mapped t hit
    obtain ⟨r,obs⟩ := SealProjection.total placed parsed v PageModel.normal
    have valid : (exampleContext (file t)).valid (file t) = true := by
      generalize file t = opt
      cases opt <;> simp only [exampleContext,Context.valid,Option.isSome_none,Option.isSome_some] <;> decide +kernel
    refine ⟨exampleContext (file t),dirs a l,file t,r,
      ⟨_,valid,rfl,ms,_,images,DiscoverSearch.recorded _ _,rfl⟩,
      SealNames.valid_iff.mp DiscoverPinned.names,check_names parsed,placed,?_,rfl,obs⟩
    rw [need_eq]
    rfl
  · rintro ⟨_,_,_,_,ok⟩
    exact upper ok

theorem lower (placed : Placed b) (debug : z < 2^64) (v : Policy) (ws : List View)
    (full : ∀ c s pre r w, Realized v c host s pre b z w r → w ∈ ws) : 26 ≤ ws.length := by
  rw [← DiscoverKinds.shape.1]
  apply FiniteViews.cardinality DiscoverKinds.shape.2
  intro w mem
  obtain ⟨_,_,_,_,ok⟩ := (exact_iff placed debug v).mp mem
  exact full _ _ _ _ _ ok

end AbiLean.DiscoverClosed
