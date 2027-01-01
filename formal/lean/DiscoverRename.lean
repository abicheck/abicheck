/- SPDX-License-Identifier: Apache-2.0 -/
import DiscoverExact
import AbiLean.DiscoverHandles

/-!
# Which bytes should be supplied to the replacement checker?

A single path can name a different provider by the time the original
descriptor is mapped. Even with a perfect trace of the supported
operations we must supply the old provider for that mapping. Reopening
the same path with the same descriptor number supplies the other one.
-/
namespace AbiLean.DiscoverRename
open DiscoverHandles (State run empty)
open DiscoverAmbiguity (old new path report)
open DiscoverFormat (Context need)
open DiscoverTranscript (Evidence)
open AliasWitness (host)
open OwnerPlacement (Bases Placed)
open OwnerModel (Report)
open DiscoverExit (verify)
set_option maxRecDepth 60000
set_option maxHeartbeats 1500000

def replay (c : Context) (b : Bases) (z : Nat) (e : Evidence)
    (bytes : Option GnuImage.Raw) : Option Report := do
  let raw ← bytes
  verify c host (path (need,raw)) none b z e

variable {c : Context} {b : Bases} {z : Nat} {e : Evidence} {r : Report}

private theorem pinned (f : RelayFiles.File) (name : f.1 = need)
    (ok : verify c host (path f) none b z e = some r) :
    replay c b z e (some f.2) = some r := by
  rcases f with ⟨n,raw⟩
  change n = need at name
  subst n
  exact ok

theorem replaced (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64)
    (pass : verify c host (path old) none b z e = some r)
    (key fd first next : Nat) (distinct : first ≠ next) :
    ∃ s t u,
      run empty [.publish key old.2,.acquire key fd,.publish key new.2,.map fd first] = some s ∧
      run s [.close fd,.acquire key fd,.map fd next] = some t ∧
      run t [.close fd] = some u ∧ u.handles fd = none ∧
      replay c b z e (s.handles fd) = some (report 7 11) ∧
      replay c b z e (s.paths key) = some (report 6 27) ∧
      replay c b z e (t.handles fd) = some (report 6 27) ∧
      replay c b z e (u.maps first) = some (report 7 11) ∧
      replay c b z e (u.maps next) = some (report 6 27) ∧
      replay c b z e (u.maps first) ≠ replay c b z e (s.paths key) := by
  obtain ⟨s,t,u,begin,handle,_,published,reopened,fresh,_,_,closed,free,one,two⟩ :=
    DiscoverHandles.rename old.2 new.2 key fd first next distinct
  obtain ⟨_,eq,_⟩ := DiscoverExact.baseline valid placed debug pass
  have a : replay c b z e (some old.2) = some (report 7 11) :=
    pinned old rfl (pass.trans (congrArg some eq))
  have g : replay c b z e (some new.2) = some (report 6 27) :=
    pinned (DiscoverPayload.edit old 6 27) rfl <|
    (DiscoverExact.edit_iff (x := 6) (y := 27) valid placed debug pass).mpr
      (by unfold DiscoverPayload.Fits; decide)
  refine ⟨s,t,u,begin,reopened,closed,free,?_⟩
  simp only [handle,published,fresh,one,two,a,g]
  exact ⟨trivial,trivial,trivial,trivial,trivial,by intro bad; cases bad⟩

end AbiLean.DiscoverRename
