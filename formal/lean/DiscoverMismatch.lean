/- SPDX-License-Identifier: Apache-2.0 -/
import DiscoverKinds
import AbiLean.SealMismatch
import AbiLean.FiniteViews

/-!
# First difference for a startup contract with discovery

Compare preload presence, then the first winning directory (or a miss),
then the visible address-free marks in order. This contract can change
even when the returned words and exit status agree. A successful baseline
means reaching the ready binding stage, independently of later CPU events.
The catalogue below is for the two-directory order [0,1].
-/
namespace AbiLean.DiscoverMismatch
open DiscoverKinds (View observe)
open SealMismatch (Ready)
open SealDomain (parse)
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open RelayFiles (File)
open AliasWitness (host)
open FiniteViews (Views)

set_option maxRecDepth 60000
set_option maxHeartbeats 3000000

def encode (v : View) : Bool × Option Nat × List SealScript.Mark :=
  (v.2.1,v.1,SealAtlas.encode v.2.2)

theorem distinct {v w : View} : encode v = encode w ↔ v = w := by
  rcases v with ⟨a,p,i⟩
  rcases w with ⟨b,q,j⟩
  simp only [encode,Prod.mk.injEq,SealAtlas.distinct]
  exact ⟨fun ⟨x,y,z⟩ => ⟨y,x,z⟩,fun ⟨x,y,z⟩ => ⟨y,x,z⟩⟩

inductive Cause where
  | preload
  | directory
  | version
  | missingPeer
  | missingSlot
  | peerWinner
  | slotWinner
  deriving DecidableEq, Repr

def catalog : List Cause :=
  [.preload,.directory,.version,.missingPeer,.missingSlot,.peerWinner,.slotWinner]

theorem size : catalog.length = 7 ∧ catalog.Nodup := by decide +kernel

theorem complete (k : Cause) : k ∈ catalog := by cases k <;> decide +kernel

/-- Loss of the dependency changes the directory field. A change in
which extra object stage is reached requires changing preload presence. -/
def inside : SealMismatch.Cause → Option Cause
  | .dependency | .extra => none
  | .version => some .version
  | .missingPeer => some .missingPeer
  | .missingSlot => some .missingSlot
  | .peerWinner => some .peerWinner
  | .slotWinner => some .slotWinner

/-- For the third field, the witness includes the common prefix of
marks and the two different heads immediately after that prefix. -/
def Witness (old new : View) (k : Cause) : Prop :=
  (old.2.1 ≠ new.2.1 ∧ k = .preload) ∨
  (old.2.1 = new.2.1 ∧ old.1 ≠ new.1 ∧ k = .directory) ∨
  (old.2.1 = new.2.1 ∧ old.1 = new.1 ∧ ∃ c,
    SealMismatch.Witness (SealAtlas.encode old.2.2) (SealAtlas.encode new.2.2) c ∧
    inside c = some k)

def diagnose (old new : View) : Option Cause :=
  if old.2.1 ≠ new.2.1 then some .preload
  else if old.1 ≠ new.1 then some .directory
  else (SealMismatch.diagnose (SealAtlas.encode old.2.2) (SealAtlas.encode new.2.2)).bind inside

variable {old new : View} {k l : Cause} {b : Bases} {z : Nat}

theorem witness_iff : diagnose old new = some k ↔ Witness old new k := by
  by_cases pre : old.2.1 = new.2.1
  · by_cases dir : old.1 = new.1
    · simp [diagnose,Witness,pre,dir,Option.bind_eq_some,SealMismatch.witness_iff]
    · simp [diagnose,Witness,pre,dir,eq_comm]
  · simp [diagnose,Witness,pre,eq_comm]

theorem unique (a : Witness old new k) (b : Witness old new l) : k = l :=
  Option.some.inj ((witness_iff.mpr a).symm.trans (witness_iff.mpr b))

theorem Witness.ne (w : Witness old new k) : encode old ≠ encode new := by
  intro eq
  cases distinct.mp eq
  rcases w with ⟨change,_⟩ | ⟨_,change,_⟩ | ⟨_,_,_,diff,_⟩
  · exact change rfl
  · exact change rfl
  · exact diff.ne rfl

private theorem checked :
    ∀ a ∈ DiscoverKinds.catalog, Ready a.2.2 → ∀ c ∈ DiscoverKinds.catalog,
      a.2.1 = c.2.1 → a.1 = c.1 →
      (SealMismatch.diagnose (SealAtlas.encode a.2.2)
        (SealAtlas.encode c.2.2)).all (fun k => (inside k).isSome) = true :=
  by decide +kernel

/-- The two omitted mark reasons cannot be the first difference once
the two discovery fields agree. -/
theorem gated (a : old ∈ DiscoverKinds.catalog) (c : new ∈ DiscoverKinds.catalog)
    (good : Ready old.2.2) (pre : old.2.1 = new.2.1) (dir : old.1 = new.1)
    {label : SealMismatch.Cause}
    (w : SealMismatch.Witness (SealAtlas.encode old.2.2) (SealAtlas.encode new.2.2) label) :
    ∃ k, inside label = some k := by
  have check := checked old a good new c pre dir
  rw [SealMismatch.witness_iff.mpr w] at check
  exact Option.isSome_iff_exists.mp check

theorem loss (a : old ∈ DiscoverKinds.catalog) (c : new ∈ DiscoverKinds.catalog)
    (good : Ready old.2.2) :
    encode old ≠ encode new ↔ ∃ k ∈ catalog, Witness old new k ∧
      ∀ l, Witness old new l → k = l := by
  constructor
  · intro diff
    suffices found : ∃ k, Witness old new k by
      obtain ⟨k,w⟩ := found
      exact ⟨k,complete _,w,fun _ => unique w⟩
    by_cases pre : old.2.1 = new.2.1
    · by_cases dir : old.1 = new.1
      · have change : SealAtlas.encode old.2.2 ≠ SealAtlas.encode new.2.2 :=
          fun same => diff (Prod.ext pre (Prod.ext dir same))
        obtain ⟨label,_,w,_⟩ := (SealMismatch.loss good).mp change
        obtain ⟨k,ok⟩ := gated a c good pre dir w
        exact ⟨k,.inr (.inr ⟨pre,dir,label,w,ok⟩)⟩
      · exact ⟨.directory,.inr (.inl ⟨pre,dir,rfl⟩)⟩
    · exact ⟨.preload,.inl ⟨pre,rfl⟩⟩
  · rintro ⟨_,_,hit,_⟩
    exact hit.ne

theorem unchanged (a : old ∈ DiscoverKinds.catalog) (c : new ∈ DiscoverKinds.catalog)
    (good : Ready old.2.2) :
    diagnose old new = none ↔ encode old = encode new := by
  constructor
  · intro no
    by_cases eq : encode old = encode new
    · exact eq
    obtain ⟨k,_,w,_⟩ := (loss a c good).mp eq
    cases no.symm.trans (witness_iff.mpr w)
  · intro same
    cases eq : diagnose old new with
    | none => rfl
    | some k => exact ((witness_iff.mp eq).ne same).elim

/-- The baseline loads a preload but selects both bindings from the
required file. This one starting point permits all seven first changes. -/
def baseline : View := (some 0,true,.dual false false)

def exampleView : Cause → View
  | .preload => (some 0,false,.single)
  | .directory => (none,true,.absent)
  | .version => (some 0,true,.version)
  | .missingPeer => (some 0,true,.peer)
  | .missingSlot => (some 0,true,.slot false)
  | .peerWinner => (some 0,true,.dual false true)
  | .slotWinner => (some 0,true,.dual true false)

theorem accepted : baseline ∈ DiscoverKinds.catalog ∧ Ready baseline.2.2 := by decide +kernel

theorem attain (k : Cause) :
    exampleView k ∈ DiscoverKinds.catalog ∧ Witness baseline (exampleView k) k := by
  rw [← witness_iff]
  cases k <;> decide +kernel

theorem priority :
    Witness baseline (none,false,.absent) .preload ∧
    Witness baseline (some 1,true,.version) .directory ∧
    Witness baseline (some 0,true,.slot true) .peerWinner := by
  simp only [← witness_iff]
  decide +kernel

structure Deployment where
  search : Search
  prior : Option File
  bases : Bases
  debug : Nat

/-- Only accepted files in the prescribed order produce a view.
Missing dependencies yield a view. Malformed present files are outside this domain. -/
def Seen (h : Host) (d : Deployment) (v : View) :=
  Placed d.bases ∧ d.search.order = [0,1] ∧ ∃ u i,
    AliasFiles.Primary h u ∧ parse h d.search d.prior d.bases d.debug = some i ∧
    observe d.search u.need d.prior i = v

variable {h : Host} {d e : Deployment} {v : View}

theorem Seen.mem (seen : Seen h d v) : v ∈ DiscoverKinds.catalog := by
  obtain ⟨_,order,_,_,main,ok,rfl⟩ := seen
  exact DiscoverKinds.upper main order ok

theorem changed (a : Seen h d old) (c : Seen h e new) (good : Ready old.2.2) :
    encode old ≠ encode new ↔ ∃ k ∈ catalog, Witness old new k ∧
      ∀ l, Witness old new l → k = l :=
  loss a.mem c.mem good

theorem pinned (placed : Placed b) (debug : z < 2^64) (mem : v ∈ DiscoverKinds.catalog) :
    ∃ s pre, Seen host ⟨s,pre,b,z⟩ v := by
  obtain ⟨s,pre,i,order,ok,eq⟩ := (DiscoverKinds.exact_iff placed debug).mp mem
  obtain ⟨u,primary,r⟩ := OwnerFiles.demand_iff.mp OwnerWitness.client
  rw [← r] at eq
  exact ⟨s,pre,placed,order,u,i,primary,ok,eq⟩

/-- All changes are attainable against one accepted raw baseline under
the same placement and debug address. -/
theorem realized (placed : Placed b) (debug : z < 2^64) :
    ∃ s pre, Seen host ⟨s,pre,b,z⟩ baseline ∧ Ready baseline.2.2 ∧
      ∀ k ∈ catalog, ∃ t post v, Seen host ⟨t,post,b,z⟩ v ∧ Witness baseline v k := by
  obtain ⟨s,pre,base⟩ := pinned placed debug accepted.1
  refine ⟨s,pre,base,accepted.2,fun k _ => ?_⟩
  obtain ⟨t,post,seen⟩ := pinned placed debug (attain k).1
  exact ⟨t,post,_,seen,(attain k).2⟩

theorem necessary (placed : Placed b) (debug : z < 2^64) {labels : List Cause}
    (full : ∀ t post v, Seen host ⟨t,post,b,z⟩ v → encode baseline ≠ encode v →
      ∃ k ∈ labels, Witness baseline v k) : 7 ≤ labels.length := by
  obtain ⟨_,_,_,_,all⟩ := realized placed debug
  rw [← size.1]
  apply FiniteViews.cardinality size.2
  intro k mem
  obtain ⟨t,post,v,seen,w⟩ := all k mem
  obtain ⟨l,hl,other⟩ := full t post v seen w.ne
  exact (unique w other).symm ▸ hl

def Change (h : Host) (old : View) (d : Deployment) (k : Cause) :=
  ∃ v, Seen h d v ∧ Witness old v k

private theorem representatives {α : Type} (seen : Deployment → α → Prop)
    (family : Deployment → Prop) (vs : List α)
    (upper : ∀ d v, seen d v → v ∈ vs) :
    ∃ ds : List Deployment, ds.length ≤ vs.length ∧ (∀ d ∈ ds, family d) ∧
      ∀ v, Views seen family v ↔ Views seen (· ∈ ds) v := by
  obtain ⟨ds,bound,sub,all⟩ := FiniteViews.choose_views seen family vs
  refine ⟨ds,bound,sub,fun v => ⟨fun old => all v ?_ old,?_⟩⟩
  · obtain ⟨_,_,hit⟩ := old
    exact upper _ _ hit
  · rintro ⟨d,mem,hit⟩
    exact ⟨d,sub d mem,hit⟩

/-- The family can be infinite and membership need not be decidable.
Each representative belongs to the original family. -/
theorem cover (h : Host) (family : Deployment → Prop) :
    ∃ ds : List Deployment, ds.length ≤ 26 ∧ (∀ d ∈ ds, family d) ∧
      ∀ v, Views (Seen h) family v ↔ Views (Seen h) (· ∈ ds) v := by
  rw [← DiscoverKinds.shape.1]
  exact representatives _ _ _ (fun _ _ seen => seen.mem)

theorem cause_cover (h : Host) (old : View) (family : Deployment → Prop) :
    ∃ ds : List Deployment, ds.length ≤ 7 ∧ (∀ d ∈ ds, family d) ∧
      ∀ k, Views (Change h old) family k ↔ Views (Change h old) (· ∈ ds) k := by
  rw [← size.1]
  exact representatives _ _ _ (fun _ k _ => complete k)

/-- Total extension used only for counting. The fallback plays no
role on accepted deployments, as shown by viewOf_eq. -/
private def viewOf (h : Host) (d : Deployment) : View :=
  match AliasFiles.parseBase h, parse h d.search d.prior d.bases d.debug with
  | some u, some i => observe d.search u.need d.prior i
  | _,_ => baseline

private theorem viewOf_eq (seen : Seen h d v) : viewOf h d = v := by
  obtain ⟨_,_,u,i,primary,ok,seen⟩ := seen
  simp only [viewOf,AliasFiles.parseBase_iff.mpr primary,ok]
  exact seen

theorem inputs_lower (placed : Placed b) (debug : z < 2^64) {ds : List Deployment}
    (full : ∀ v, Views (Seen host) (fun _ => True) v → Views (Seen host) (· ∈ ds) v) :
    26 ≤ ds.length := by
  have all : ∀ v ∈ DiscoverKinds.catalog, v ∈ ds.map (viewOf host) := by
    intro v mem
    obtain ⟨_,_,seen⟩ := pinned placed debug mem
    obtain ⟨d,hd,obs⟩ := full v ⟨_,trivial,seen⟩
    exact List.mem_map.mpr ⟨d,hd,viewOf_eq obs⟩
  have lower := FiniteViews.cardinality DiscoverKinds.shape.2 all
  rwa [DiscoverKinds.shape.1,List.length_map] at lower

theorem changes_lower (placed : Placed b) (debug : z < 2^64) {ds : List Deployment}
    (full : ∀ k, Views (Change host baseline) (fun _ => True) k →
      Views (Change host baseline) (· ∈ ds) k) : 7 ≤ ds.length := by
  let label := fun d => (diagnose baseline (viewOf host d)).getD .preload
  have all : ∀ k ∈ catalog, k ∈ ds.map label := by
    intro k _
    obtain ⟨_,_,seen⟩ := pinned placed debug (attain k).1
    obtain ⟨d,hd,v,obs,w⟩ := full k ⟨_,trivial,_,seen,(attain k).2⟩
    apply List.mem_map.mpr
    exact ⟨d,hd,by simp only [label,viewOf_eq obs,witness_iff.mpr w,Option.getD_some]⟩
  have lower := FiniteViews.cardinality size.2 all
  rwa [size.1,List.length_map] at lower

end AbiLean.DiscoverMismatch
