/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OriginReceipt

/-!
# Map the authenticated samples in trace order

Each pair of logical mapping identifiers records the reservation and the
fixed overlay, including the parts later shadowed. Address-level reads
use the overlay rules separately. Publishing other names is unrestricted.
-/
namespace AbiLean.OriginMapping
open OriginReceipt
open OriginPlan (sites)
open OriginStore (Inventory run empty script blocks backing Updates State)
open DiscoverMemory (file)
open DiscoverFormat (Context need)
open OwnerPath (Search select)
open OwnerPlacement (Bases)
open RelayFiles (File)
open AliasFiles (Host)
open LiveSpace (Site)
open DiscoverTranscript (Evidence)
open OwnerModel (Report)

def loads (c : Context) (s : Search) (pre : Option File) (keys : Keys) :=
  (sites s pre).map fun site => (keys site,(c.names s).path site)

def Backed (h : Host) (s : Search) (pre : Option File) (cap : Capture) (t : State) :=
  ∀ i site, (sites s pre)[i]? = some site →
    ∃ f obj, file h s pre site = some f ∧ obj ∈ cap.samples ∧
      obj.key = cap.keys site ∧ obj.mask = 15 ∧ obj.bytes = f.2 ∧
      t.maps (2*i) = some obj.key ∧ t.maps (2*i+1) = some obj.key ∧
      backing (inventory cap.samples) t (2*i) = some f.2 ∧
      backing (inventory cap.samples) t (2*i+1) = some f.2

def Stable (h : Host) (s : Search) (pre : Option File) (cap : Capture) (state : State) :=
  state.fds 3 = none ∧
    ∀ suffix t, run (inventory cap.samples) state suffix = some t → Backed h s pre cap t

variable {h : Host} {s : Search} {pre : Option File} {c : Context} {b : Bases}
  {z : Nat} {cap : Capture} {r : Report} {e : Evidence} {v : PhaseCheck.Policy}

theorem sample {xs : List Sample} {key : Nat} {raw : GnuImage.Raw}
    (ok : inventory xs key = some raw) :
    ∃ obj ∈ xs, obj.key = key ∧ obj.mask = 15 ∧ obj.bytes = raw := by
  obtain ⟨obj,found,inv⟩ := Option.bind_eq_some.mp ok
  exact ⟨obj,List.mem_of_find?_eq_some found,beq_iff_eq.mp (List.find?_some (p := fun (row : Sample) => row.key == key) found),
    by simpa [Option.ite_none_right_eq_some] using inv⟩

theorem realize (ok : Bound h s pre cap.keys (inventory cap.samples))
    (c : Context) (before between : Updates) :
    ∃ state, run (inventory cap.samples) empty
      (script (blocks (loads c s pre cap.keys)) before between) = some state ∧
      Stable h s pre cap state := by
  have available : ∀ p ∈ loads c s pre cap.keys, ∃ raw, inventory cap.samples p.1 = some raw := by
    intro p mem
    obtain ⟨site,active,rfl⟩ := List.mem_map.mp mem
    obtain ⟨f,_,found⟩ := ok site active
    exact ⟨_,found⟩
  obtain ⟨state,ran,free,all⟩ := OriginStore.numbered _ _ available before between
  refine ⟨state,ran,free,?_⟩
  intro suffix t more i site hit
  obtain ⟨f,chosen,found⟩ := ok site (List.mem_of_getElem? hit)
  obtain ⟨obj,mem,key,mask,eq⟩ := sample found
  obtain ⟨a,d,x,y⟩ := all suffix t more i (cap.keys site) ((c.names s).path site)
    (by simp [loads,hit])
  exact ⟨f,obj,chosen,mem,key,mask,eq,key.symm ▸ a,key.symm ▸ d,x.trans found,y.trans found⟩

theorem bound_owner (ok : Accepted v c h s pre b z e cap r) :
    ∃ raw, inventory cap.samples (cap.keys .owner) = some raw ∧
      select s need = some (need,raw) ∧
      OwnerModel.inspect h (some (need,raw)) pre PageModel.normal = some r := by
  obtain ⟨cert,_,⟨f,hit⟩,_,bound,_⟩ := ok
  obtain ⟨g,found,kept⟩ := bound .owner ((OriginPlan.mem_iff h).mpr ⟨f,hit⟩)
  change select s need = some g at found
  obtain ⟨_,_,_,order,early,pick⟩ := OwnerPath.select_iff.mp found
  have result := (cert.first order early pick).2.1
  have pair : g = (need,g.2) := Prod.ext pick.1 rfl
  exact ⟨g.2,kept,by rw [found,← pair],by rw [← pair]; exact result⟩

end AbiLean.OriginMapping
