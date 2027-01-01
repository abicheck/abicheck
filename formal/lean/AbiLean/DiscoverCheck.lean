/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverPlan
import AbiLean.DiscoverTranscript
import AbiLean.SealProjection

/-!
# File activity, diagnostic bytes and ABI observations for one process

The caller supplies file contents, the installation environment and bases.
The same selected files determine the link-map headers, the positions of
open and map calls, the symbol tables and the client's observations.
-/
namespace AbiLean.DiscoverCheck
open DiscoverFormat (Context need shared opened)
open DiscoverTranscript (Evidence Accept)
open DiscoverPlan (Discovery)
open AliasFiles (Host)
open OwnerPath (Search Chosen)
open OwnerPlacement (Bases Placed)
open OwnerModel (Report)
open RelayFiles (File)
open PhaseCheck (Policy)

def Certified (v : Policy) (c : Context) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (e : Evidence) (r : Report) :=
  ∃ p, Discovery c h s pre b p ∧ Accept v p (c.names s) h s pre b z e r

def verify (c : Context) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (e : Evidence) : Option Report := do
  let p ← DiscoverPlan.plan c h s pre b
  DiscoverTranscript.verify p (c.names s) h s pre b z e

variable {c : Context} {h : Host} {s : Search} {pre : Option File} {b : Bases}
  {z : Nat} {e : Evidence} {r : Report} {v : Policy}

theorem verify_iff (v : Policy) :
    verify c h s pre b z e = some r ↔ Certified v c h s pre b z e r := by
  constructor
  · intro yes
    obtain ⟨p,dis,ok⟩ := Option.bind_eq_some.mp yes
    exact ⟨p,DiscoverPlan.plan_iff.mp dis,(DiscoverTranscript.verify_iff v).mp ok⟩
  · rintro ⟨p,dis,ok⟩
    exact Option.bind_eq_some.mpr ⟨p,DiscoverPlan.plan_iff.mpr dis,(DiscoverTranscript.verify_iff v).mpr ok⟩

theorem Certified.previous (ok : Certified v c h s pre b z e r) :
    ∃ t calls, DiscoverStrace.Trace b r.event e.trace t ∧
    SealNames.verify h s pre b z (c.names s) e.log (DiscoverTape.ops t) e.tokens e.status =
      some (calls,r) := by
  obtain ⟨_,_,pass⟩ := ok
  exact DiscoverTranscript.previous pass

theorem Certified.projection (ok : Certified v c h s pre b z e r) :
    Placed b ∧ ∃ i, SealDomain.parse h s pre b z = some i ∧
    e.tokens = (SealAtlas.encode (SealAtlas.classify i)).map (SealReceipt.render b) ∧
    OwnerSearch.inspect h s pre PageModel.normal = some r := by
  obtain ⟨_,_,_,_,placed,_,_,_,obs,_,_,_,_,_,labels,_⟩ := ok
  obtain ⟨es,run,_⟩ := id obs
  obtain ⟨⟨i,parsed,_⟩,_⟩ := (SealCertificate.run_iff placed).mp run
  obtain ⟨rfl,result⟩ := (SealProjection.parses placed parsed).mp obs
  exact ⟨placed,i,parsed,labels.symm,result⟩

/-- Even if validation fails after opening the owner, every visited
installation directory has the predicted actual open outcome. The
unvisited suffix has no effect on the first-hit trace. -/
theorem Certified.attempts (ok : Certified v c h s pre b z e r) :
    ∃ t, DiscoverStrace.Trace b r.event e.trace t ∧
      ∀ d f, (d,f) ∈ DiscoverSearch.attempts s need →
        OwnerPath.probe s need d = f ∧ ∃ x y, t = x ++
          .inr (some (opened (c.dir d ++ "/" ++ shared) f.isSome)) :: y := by
  obtain ⟨_,⟨_,_,ms,rows,_,recorded,rfl⟩,_,_,_,_,t,_,_,trace,_,joint,_⟩ := ok
  cases DiscoverSearch.attempts_iff.mpr recorded
  exact ⟨t,trace,fun d f m => ⟨DiscoverSearch.outcome m,DiscoverPlan.tried m joint⟩⟩

/-- The binding trace cannot point at the later copy after an earlier
successful open, including a version or symbol refusal. -/
theorem Certified.first {d : Nat} {f : File} {front back : List Nat}
    (ok : Certified v c h s pre b z e r) (order : s.order = front ++ d :: back)
    (early : OwnerPath.Miss s need front) (hit : OwnerPath.Hit s need d f) :
    (c.names s).path .owner = c.dir d ++ "/" ++ shared ∧
    OwnerModel.inspect h (some f) pre PageModel.normal = some r ∧
    ∃ t x y, DiscoverStrace.Trace b r.event e.trace t ∧
      t = x ++ .inr (some (opened (c.dir d ++ "/" ++ shared) true)) :: y := by
  have last := DiscoverSearch.found order early hit
  have won := DiscoverFormat.path_chosen (c := c) (s := s) (d := d) (f := f)
    (by rw [last,List.getLast?_concat])
  obtain ⟨t,trace,all⟩ := ok.attempts
  obtain ⟨_,x,y,atOpen⟩ := all d (some f) (by simp [last])
  obtain ⟨_,_,_,_,result⟩ := ok.projection
  obtain ⟨_,_,⟨u,main,matchKeys⟩,_⟩ := ok
  have key : u.need = need := matchKeys.2.2.1
  rw [OwnerSearch.inspect_of main,key,OwnerPath.select_iff.mpr won.1] at result
  exact ⟨won.2,result,t,x,y,trace,atOpen⟩

end AbiLean.DiscoverCheck
