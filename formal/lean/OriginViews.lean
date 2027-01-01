/- SPDX-License-Identifier: Apache-2.0 -/
import OriginClosed

/-!
# Exact views of the model with a selected backing object

Measure the image of the independently specified deployment relation.
The upper bound also applies to every accepted receipt. The lower bound
constructs model executions with independent samples and descriptor
reuse. It does not assume that Linux emits every predicted trace.
-/
namespace AbiLean.OriginViews
open OriginReceipt
open OriginStore (Updates run empty script blocks)
open OriginMapping (loads Stable)
open DiscoverKinds (View)
open DiscoverFormat (Context need)
open DiscoverTranscript (Evidence)
open OwnerPath (Search select)
open OwnerPlacement (Bases Placed)
open RelayFiles (File)
open AliasFiles (Host)
open AliasWitness (host)
open OwnerModel (Report)
open PhaseCheck (Policy)

def catalog := DiscoverKinds.catalog.filter (fun w => w.1.isSome)

theorem shape : catalog.length = 24 ∧ catalog.Nodup := by decide +kernel

def Realized (v : Policy) (c : Context) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (w : View) (r : Report) :=
  DiscoverClosed.Realized v c h s pre b z w r ∧ (∃ f, select s need = some f) ∧
    ∃ cap, Distinct s pre cap ∧ Bound h s pre cap.keys (inventory cap.samples) ∧
      ∀ before between : Updates, ∃ state, run (inventory cap.samples) empty
        (script (blocks (loads c s pre cap.keys)) before between) = some state ∧
        Stable h s pre cap state

variable {v : Policy} {c : Context} {h : Host} {s : Search} {pre : Option File}
  {b : Bases} {z : Nat} {w : View} {r : Report} {e : Evidence} {cap : Capture}

theorem upper (ok : Realized v c h s pre b z w r) : w ∈ catalog := by
  obtain ⟨model,⟨f,pick⟩,_⟩ := ok
  refine List.mem_filter.mpr ⟨DiscoverClosed.upper model,?_⟩
  rw [model.2.2.2.2.1,Option.isSome_iff_ne_none,ne_eq,DiscoverSearch.winner_none,
    ← OwnerPath.select_iff,pick]
  exact Option.some_ne_none _

theorem accepted (pass : verify c h s pre b z e cap = some r) (v : Policy) :
    ∃ w ∈ catalog, Realized v c h s pre b z w r ∧
      e.tokens = (SealAtlas.encode w.2.2).map (SealReceipt.render b) := by
  obtain ⟨cert,_,hit,dist,bound,_⟩ := (verify_iff v).mp pass
  obtain ⟨w,_,seen,tokens⟩ := DiscoverClosed.accept cert
  have ok : Realized v c h s pre b z w r :=
    ⟨seen,hit,cap,dist,bound,OriginMapping.realize bound c⟩
  exact ⟨w,upper ok,ok,tokens⟩

private def keys : Keys
  | .app => 0
  | .left => 1
  | .right => 2
  | .owner => 3
  | .extra => 4

private theorem samples {f : File} (pick : select s need = some f) (h : Host)
    (pre : Option File) :
    ∃ cap, Distinct s pre cap ∧ Bound h s pre cap.keys (inventory cap.samples) := by
  let core : List Sample := [⟨1,15,h.left.2⟩,⟨2,15,h.right.2⟩,⟨3,15,f.2⟩]
  let all := core ++ (pre.toList.map fun p => Sample.mk 4 15 p.2)
  refine ⟨⟨"",0,keys,all⟩,?_,?_⟩
  · cases pre <;> simp [Distinct,all,core,OriginPlan.sites,pick,keys]
  · intro site mem
    cases pre <;> cases site <;> simp [OriginPlan.sites,pick] at mem
    all_goals
      first | exact ⟨_,rfl,rfl⟩ | exact ⟨_,pick,rfl⟩

theorem exact_iff (placed : Placed b) (debug : z < 2^64) (v : Policy) :
    w ∈ catalog ↔ ∃ c s pre r, Realized v c host s pre b z w r := by
  constructor
  · intro mem
    obtain ⟨row,someKey⟩ := List.mem_filter.mp mem
    obtain ⟨c,s,pre,r,model⟩ := (DiscoverClosed.exact_iff placed debug v).mp row
    rw [model.2.2.2.2.1,Option.isSome_iff_ne_none,ne_eq,DiscoverSearch.winner_none,
      ← OwnerPath.select_iff] at someKey
    obtain ⟨f,pick⟩ := Option.ne_none_iff_exists'.mp someKey
    obtain ⟨cap,dist,bound⟩ := samples pick host pre
    exact ⟨_,_,_,_,model,⟨_,pick⟩,cap,dist,bound,OriginMapping.realize bound c⟩
  · rintro ⟨_,_,_,_,ok⟩
    exact upper ok

theorem lower (placed : Placed b) (debug : z < 2^64) (v : Policy) (ws : List View)
    (full : ∀ c s pre r w, Realized v c host s pre b z w r → w ∈ ws) : 24 ≤ ws.length := by
  rw [← shape.1]
  apply FiniteViews.cardinality shape.2
  intro w mem
  obtain ⟨_,_,_,_,ok⟩ := (exact_iff placed debug v).mp mem
  exact full _ _ _ _ _ ok

end AbiLean.OriginViews
