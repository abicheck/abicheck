/- SPDX-License-Identifier: Apache-2.0 -/
import SealExamples
import AbiLean.DiscoverSearch

/-!
# Exact discovery and binding quotient for two directories

Observe the winning directory, whether a preload is present, and the
ordered binding kind. A missing required object has no winning directory.
An earlier object can be present even when it supplies neither symbol.
-/
namespace AbiLean.DiscoverKinds
open SealAtlas (Kind classify)
open SealDomain (parse)
open AliasFiles (Host Primary Base Data)
open AliasWitness (host)
open DsoLoad (Bytes)
open RelayFiles (File)
open PhaseData (Inputs)
open OwnerPath (Search Chosen select)
open OwnerPlacement (Bases Placed)
open OwnerWitness (Id request dirs file info deployments)

set_option maxRecDepth 60000
set_option maxHeartbeats 3000000

abbrev View := Option Nat × Bool × Kind

def observe (s : Search) (need : Bytes) (pre : Option File) (i : Option Inputs) : View :=
  (DiscoverSearch.winner s need, pre.isSome, classify i)

def hits : List (Bool × Kind) :=
  [(false,.version),(false,.peer),(false,.slot false),(false,.single),
   (true,.version),(true,.peer),(true,.slot false),(true,.slot true),
   (true,.dual false false),(true,.dual false true),(true,.dual true false),
   (true,.dual true true)]

def catalog : List View :=
  [(none,false,.absent),(none,true,.absent)] ++
    hits.map (fun k => (some 0,k)) ++ hits.map (fun k => (some 1,k))

theorem shape : catalog.length = 26 ∧ catalog.Nodup := by decide +kernel

variable {h : Host} {u : Base} {s : Search} {pre : Option File} {b : Bases}
  {z : Nat} {i : Option Inputs} {v : View}

private theorem hit {f : File} {need : Bytes} {k : Bool × Kind}
    (ord : s.order = [0,1]) (pick : Chosen s need (some f)) (known : k ∈ hits) :
    (DiscoverSearch.winner s need,k) ∈ catalog := by
  obtain ⟨before,d,after,eq,miss,yes⟩ := pick
  rw [DiscoverSearch.winner_some.mpr ⟨before,after,f,eq,miss,yes⟩]
  have mem : d ∈ s.order := by simp [eq]
  have row : (some d,k) ∈ hits.map (fun p => (some d,p)) :=
    List.mem_map.mpr ⟨k,known,rfl⟩
  simp [ord] at mem
  simp only [catalog,List.mem_append]
  rcases mem with rfl|rfl
  · exact .inl (.inr row)
  · exact .inr row

private theorem single (u : Base) (d : Data) :
    (false,classify (some ⟨u,d,none⟩)) ∈ hits := by
  simp only [classify,SealLookup.choose,Option.any_none,Option.isSome_none]
  split <;> decide

private theorem dual (u : Base) (d t : Data) :
    (true,classify (some ⟨u,d,some t⟩)) ∈ hits := by
  simp only [classify,Option.isSome_some,if_true]
  generalize SealLookup.choose _ = r
  rcases r with ⟨a,c,stop⟩
  cases stop <;> cases a <;> cases c <;> simp [hits]

/-- The upper bound applies to every accepted host and search in this order. -/
theorem upper (primary : Primary h u) (ord : s.order = [0,1])
    (parsed : parse h s pre b z = some i) : observe s u.need pre i ∈ catalog := by
  have same {w} (p : Primary h w) : u = w :=
    Option.some.inj ((AliasFiles.parseBase_iff.mpr primary).symm.trans
      (AliasFiles.parseBase_iff.mpr p))
  obtain ⟨selected,_⟩ := SealDomain.parse_iff.mp parsed
  unfold observe
  cases selected with
  | absent main miss _ =>
    rw [same main,DiscoverSearch.winner_none.mpr miss]
    cases pre <;> simp only [Option.isSome_none,Option.isSome_some] <;> decide
  | single main pick plain _ _ =>
    rw [same main,plain]
    exact hit ord pick (single _ _)
  | dual main pick early _ _ _ =>
    rw [same main,early]
    exact hit ord pick (dual _ _ _)

abbrev Trial := Id × Id × Id

/-- Reuse the selected file and preload from each pinned deployment.
One additional pairing leaves the right symbol with the required object,
then fails on the left symbol despite a preload. -/
def trials : List Trial :=
  let pairs := deployments.map fun r => (OwnerWitness.winner r.1 r.2.1,r.2.2.1)
  ((Id.missingSlot,Id.beforeNeither) :: pairs).flatMap fun (d,t) =>
    [(d,.absent,t),(.absent,d,t)]

def key (r : Trial) : View :=
  (DiscoverSearch.winner (dirs r.1 r.2.1) request.need, (file r.2.2).isSome,
   SealExamples.predict request (info (OwnerWitness.winner r.1 r.2.1)) (info r.2.2))

def result (r : Trial) :=
  OwnerModel.evaluate request (info (OwnerWitness.winner r.1 r.2.1))
    (info r.2.2) PageModel.normal

theorem covered : ∀ v ∈ catalog, ∃ r ∈ trials, key r = v ∧ (result r).isSome = true :=
  by decide +kernel

/-- Expose the directory files, selected bytes and preload as pinned IDs
so additional checks can reuse their individual file certificates. -/
theorem lower (mem : v ∈ catalog) (placed : Placed b) (debug : z < 2^64) :
    ∃ a l t j : Id, ∃ i,
      select (dirs a l) request.need = file j ∧
      parse host (dirs a l) (file t) b z = some i ∧
      observe (dirs a l) request.need (file t) i = v := by
  obtain ⟨⟨a,l,t⟩,_,rfl,ok⟩ := covered v mem
  obtain ⟨r,eq⟩ := Option.isSome_iff_exists.mp ok
  have old := OwnerWitness.one (a := a) (l := l) (t := t) (r := r) placed eq
  obtain ⟨i,sel,ready⟩ := SealGuard.pinned placed debug old
  have parsed := SealDomain.parse_iff.mpr ⟨sel,ready⟩
  have pred := SealExamples.prediction parsed (d := info (OwnerWitness.winner a l))
    (by rw [OwnerWitness.choose]; exact OwnerWitness.info_ok _) (OwnerWitness.info_ok t)
  refine ⟨a,l,t,_,i,OwnerWitness.choose a l,parsed,?_⟩
  rw [observe,pred]
  rfl

theorem exact_iff (placed : Placed b) (debug : z < 2^64) :
    v ∈ catalog ↔ ∃ s pre i, s.order = [0,1] ∧
      parse host s pre b z = some i ∧ observe s request.need pre i = v := by
  constructor
  · intro mem
    obtain ⟨a,l,t,_,i,_,parsed,eq⟩ := lower mem placed debug
    exact ⟨dirs a l,file t,i,rfl,parsed,eq⟩
  · rintro ⟨s,pre,i,ord,parsed,rfl⟩
    obtain ⟨u,primary,eq⟩ := OwnerFiles.demand_iff.mp OwnerWitness.client
    rw [← eq]
    exact upper primary ord parsed

#print axioms shape
#print axioms upper
#print axioms lower
#print axioms exact_iff
end AbiLean.DiscoverKinds
