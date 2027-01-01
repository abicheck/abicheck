/- SPDX-License-Identifier: Apache-2.0 -/
import LiveGuard
import OwnerMinimum
import AbiLean.LiveCertificate

/-!
# Exact loss catalogs under the live metadata guard

The file checks are proved on all pinned candidates. The disjoint
file-backed seed has room for arbitrary values in both words. Editing
only that payload leaves the headers and dynamic tags, hence the guard,
unchanged. All diagnoses transfer to actual guarded searches.
-/
namespace AbiLean.LiveMinimum
open AliasWitness (host disjoint)
open AliasModel (Event Seen success)
open AliasFiles (Base Data Host Primary Supplied)
open LiveCertificate (Domain Execution)
open LiveInstall (Order)
open OwnerPlacement (Bases Placed)
open OwnerLoss (Witness ExitWitness)
open OwnerPath (Search)
open RelayFiles (File)
open PageModel (Mode normal modes)
open GnuImage (Raw Covers offsetOf)
open DataMemory (load)
open LiveRead (extraOK fileOK)
set_option maxHeartbeats 50000000
set_option maxRecDepth 60000

theorem guarded : AliasWitness.cases.all extraOK = true := by decide +kernel

theorem edges : AliasEdges.cases.all extraOK = true := by decide +kernel

theorem room : AliasReach.certificate disjoint 12284 12288 4096 = true := by decide +kernel

variable {h : Host} {u : Base} {d : Data} {f : File} {c : Option File}
  {p q x y cut : Nat} {e : Event} {b : Bases}

private theorem common (src : Raw) (left : cut ≤ p) (right : cut ≤ q) (endFile : cut ≤ src.size) :
    DataPrefix.Same src (AliasEdit.put src p q x y) cut := by
  refine ⟨AliasEdit.size _ _ _ _ _,?_⟩
  intro off n fit
  apply List.ext_getElem?
  intro i
  rw [GnuImage.slice_eq,GnuImage.slice_eq,List.getElem?_take,List.getElem?_take,
    List.getElem?_drop,List.getElem?_drop]
  split
  · change (AliasEdit.put src p q x y)[off+i]? = src[off+i]?
    exact AliasEdit.outside (by omega) (by omega) (by omega)
  · rfl

private theorem installed {src : Raw} {addr value : Nat} (fit : addr+4 ≤ src.size)
    (hit : load (AliasBytes.place (fun j => src[j]?) p 4 q 4 x y) addr 4 = some value) :
    load (fun j => (AliasEdit.put src p q x y)[j]?) addr 4 = some value := by
  refine Eq.trans (DataMemory.load_same ?_) hit
  intro j lt
  have bound : addr+j < src.size := by omega
  obtain ⟨v,ok⟩ := Option.ne_none_iff_exists'.mp (AliasBytes.present hit lt)
  simp [AliasEdit.put,Array.getElem?_eq_getElem,Array.getElem_ofFn,bound,ok]

theorem data_stable {i : GnuImage.Image} {raw : Raw}
    (old : PageImage.Profile i.raw i) (same : DataPrefix.Same i.raw raw cut)
    (front : 4096 ≤ cut) : LiveRead.data {i with raw := raw} = LiveRead.data i := by
  have eq := same.headers front old.1
  simp only [LiveRead.data,LiveRead.leaf,LiveTags.windows,LiveTags.segment,eq,
    LiveSlices.owner,GnuTables.tag]

/-- A guard is stable if a file-backed payload edit past the protected
prefix preserves acceptance. This also applies to initialization checks. -/
def Stable (check : Option File → Bool) :=
  ∀ {f : File} {i : GnuImage.Image} {raw : Raw} {cut : Nat},
    PageImage.Profile f.2 i → PageImage.Profile i.raw i → DataPrefix.Same i.raw raw cut →
    4096 ≤ cut → PageImage.Profile raw {i with raw} →
    check (some f) = true → check (some (f.1,raw)) = true

variable {check : Option File → Bool}

theorem stable_of (test : GnuImage.Image → Bool)
    (shape : ∀ f : File, check (some f) = (PageImage.parse f.2).any test)
    (stable : ∀ {i : GnuImage.Image} {raw : Raw} {cut : Nat},
      PageImage.Profile i.raw i → DataPrefix.Same i.raw raw cut → 4096 ≤ cut →
      test {i with raw} = test i) : Stable check := by
  intro f i raw cut file old same front next safe
  rw [shape,(PageImage.parse_iff _ _).mpr file,Option.any_some] at safe
  rw [shape,(PageImage.parse_iff _ _).mpr next,Option.any_some,stable old same front,safe]

theorem live_stable : Stable extraOK := stable_of LiveRead.data (fun _ => rfl) data_stable

/-- The two edited ranges can share bytes. The compatibility condition
is exactly the one used by the single-image file construction. -/
theorem replace_for (stable : Stable check) (base : Primary h u) (file : Supplied u f d) (bound : AliasLink.Bound u d)
    (safe : check (some f) = true) (editable : AliasEdit.Room d cut)
    (joint : AliasBytes.Joint d.p 4 d.q 4 x y) :
    ∃ g, check (some g) = true ∧ Seen h (some g) normal (success x y) := by
  have ⟨front,dyn,_,_,_,_,_,_,seg,member,_,a,b,lo,hi⟩ := editable
  have translate : AliasBytes.Joint (offsetOf seg d.p) 4 (offsetOf seg d.q) 4 x y := by
    apply (AliasBytes.relocate _).mp joint
    intro j _ k _
    have l := a.1
    have r := b.1
    unfold offsetOf
    omega
  have inside {p : Nat} (cov : Covers d.img.raw seg p 4) :
      offsetOf seg p + 4 ≤ d.img.raw.size := by
    obtain ⟨_,_,_,_⟩ := cov
    unfold offsetOf
    omega
  let raw := AliasEdit.put d.img.raw (offsetOf seg d.p) (offsetOf seg d.q) x y
  let t : Data := {d with img := {d.img with raw := raw}}
  have same : DataPrefix.Same d.img.raw raw cut :=
    common _ lo hi (Nat.le_trans lo (Nat.le_trans (Nat.le_add_right _ _) (inside a)))
  have old : PageImage.Profile d.img.raw d.img := by
    have eq : d.img.raw = f.2 := by
      obtain ⟨_,_,_,_,_,_,_,rawEq,_⟩ := file.1
      exact rawEq
    exact eq.symm ▸ file.1
  have next : PageImage.Profile raw t.img :=
    AliasEdit.profile old same front (fun s h => of_decide_eq_true (List.all_eq_true.mp dyn s h))
  have new : Supplied u (f.1,raw) t :=
    ⟨next,AliasEdit.metadata file.2.1 editable same,file.2.2⟩
  have ready : AliasLink.Bound u t :=
    (AliasLink.binds_iff base new).mpr ((AliasLink.binds_iff base file).mp bound)
  have l : Covers raw seg d.p 4 := by unfold Covers; rw [same.size]; exact a
  have r : Covers raw seg d.q 4 := by unfold Covers; rw [same.size]; exact b
  obtain ⟨fx,fy,agree⟩ := AliasBytes.joint_iff.mp translate
  refine ⟨_,stable file.1 old same front next safe,.ran base rfl new ready
    (.returned rfl (by intro i _; simp [PageModel.policy,normal]) ?_
      (by intro i _; simp [PageModel.policy,normal]) ?_)⟩
  · exact AliasEdit.from_raw next member l
      (installed (inside a) (AliasBytes.place_left _ fx (offsetOf seg d.q) 4 y))
  · exact AliasEdit.from_raw next member r
      (installed (inside b) (AliasBytes.place_right _ fy agree))

theorem replace (base : Primary h u) (file : Supplied u f d) (bound : AliasLink.Bound u d)
    (safe : fileOK f = true) (editable : AliasEdit.Room d cut)
    (joint : AliasBytes.Joint d.p 4 d.q 4 x y) :
    ∃ g, fileOK g = true ∧ Seen h (some g) normal (success x y) :=
  replace_for live_stable base file bound safe editable joint

theorem edit_seed_for (stable : Stable check) (tested : AliasWitness.cases.all check = true)
    (seed : AliasReach.certificate disjoint 12284 12288 4096 = true)
    (a : x < 2^32) (b : y < 2^32) :
    ∃ c, check c = true ∧ Seen host c normal (success x y) := by
  have old : Seen host disjoint normal (success 7 11) := AliasWitness.baseline
  have safe := List.all_eq_true.mp tested disjoint (List.mem_of_getElem? (n := 2) rfl)
  generalize disjoint = c at old safe seed
  cases old with
  | @ran u f d _ base found file bound _ =>
    rw [found] at safe seed
    have provider := (AliasTables.owner_iff _ _).mpr (show d.img = d.img ∧
      AliasTables.Provider d from ⟨rfl,file.2.1⟩)
    simp [AliasReach.certificate,(PageImage.parse_iff _ _).mpr file.1,provider] at seed
    have pair : AliasBytes.Joint d.p 4 d.q 4 x y := by
      rw [seed.1,seed.2.1]
      exact (AliasBytes.separate (.inl (by decide))).mpr ⟨a,b⟩
    obtain ⟨f',accepted,obs⟩ := replace_for stable base file bound safe seed.2.2 pair
    exact ⟨some f',accepted,obs⟩

/-- Expose the selected file as well as the observations of the search. -/
theorem selection {m : Mode} (obs : Seen host c m e) :
    ∃ s u, Primary host u ∧ OwnerPath.Chosen s u.need c ∧
      OwnerCertificate.Domain host s none ∧ OwnerMinimum.Lifts host c s := by
  obtain ⟨u,base,files⟩ := obs.domain
  let s := OwnerPath.two u.need c none
  have found : OwnerPath.select s u.need = c := by
    unfold s
    cases c with
    | none => rw [OwnerPath.two_select]; rfl
    | some f =>
      obtain ⟨_,file⟩ := files f rfl
      exact OwnerPath.two_first file.2.2.1 none
  have chosen := OwnerPath.select_iff.mp found
  have embedded : OwnerMinimum.Lifts host c s := by
    intro mode
    rw [OwnerProbes.events,OwnerSearch.inspect_of base,found]
    cases c with
    | none =>
      rw [OwnerCertificate.absent base (by simp)]
      simp [AliasModel.inspect,bind,AliasFiles.parseBase_iff.mpr base]
    | some f =>
      obtain ⟨d,file⟩ := files f rfl
      rw [OwnerSingle.plain base file]
      cases AliasModel.inspect host (some f) mode with
      | none => rfl
      | some event => cases event <;> rfl
  exact ⟨s,u,base,chosen,⟨u,c,base,chosen,u,base,files,by simp⟩,embedded⟩

/-- Commit to the search result and check the selected file, including
the no-hit case. All placements and legal orders use the same search. -/
theorem lift {m : Mode} (safe : extraOK c = true) (obs : Seen host c m e) :
    ∃ s, Domain host s none ∧ ∀ b, Placed b → ∀ o,
      ∃ v, Execution o host s none m b v ∧ v.event = e := by
  obtain ⟨s,u,base,chosen,dom,embedded⟩ := selection obs
  have guard : LiveCertificate.allowed host s none = true := by
    rw [LiveCertificate.chosen base chosen]
    cases c with
    | none => rfl
    | some f =>
      change fileOK f = true at safe
      simp only [LiveRead.guard,LiveGuard.client,safe,extraOK,Bool.and_self]
  refine ⟨s,⟨dom,guard⟩,?_⟩
  intro b placed o
  simp only [LiveCertificate.snapshot placed guard]
  exact (embedded.event_iff placed).mp obs

def Attained (e : Event) := ∃ c m, extraOK c = true ∧ Seen host c m e

private theorem table {cases : List (Option File)} {rows : List (List Event)}
    (matrix : cases.map (fun c => modes.map (AliasModel.inspect host c)) =
      rows.map (List.map some))
    (tested : cases.all check = true) (member : e ∈ rows.flatten) :
    ∃ c m, check c = true ∧ Seen host c m e := by
  obtain ⟨row,hit,inside⟩ := List.mem_flatten.mp member
  have matrixRow := List.mem_map_of_mem (List.map (@some Event)) hit
  rw [← matrix] at matrixRow
  obtain ⟨c,mem,eq⟩ := List.mem_map.mp matrixRow
  have one := List.mem_map_of_mem some inside
  rw [← eq] at one
  obtain ⟨m,_,seen⟩ := List.mem_map.mp one
  exact ⟨c,m,List.all_eq_true.mp tested c mem,AliasModel.inspect_iff.mp seen⟩

theorem baseline :
    ∃ s, Domain host s none ∧ ∀ b, Placed b → ∀ o,
      ∃ v, Execution o host s none normal b v ∧ v.event = .returned 7 11 123 :=
  lift (List.all_eq_true.mp guarded disjoint (List.mem_of_getElem? (n := 2) rfl))
    AliasWitness.baseline

theorem all_pairs (a : x < 2^32) (b : y < 2^32) :
    ∃ s, Domain host s none ∧ ∀ b, Placed b → ∀ o,
      ∃ v, Execution o host s none normal b v ∧ v.event = success x y := by
  obtain ⟨c,safe,seen⟩ := edit_seed_for live_stable guarded room a b
  exact lift safe seen

theorem observations_for (stable : Stable check) (first : AliasWitness.cases.all check = true)
    (oddCases : AliasEdges.cases.all check = true) (member : e ∈ AliasWitness.observations) :
    ∃ c m, check c = true ∧ Seen host c m e := by
  rcases List.mem_append.mp member with row|edit
  · rcases List.mem_append.mp row with standard|odd
    · exact table AliasWitness.checked first standard
    · exact table (AliasWitness.same_host ▸ AliasEdges.checked) oddCases odd
  · obtain ⟨p,hit,rfl⟩ := List.mem_map.mp edit
    have fits : ∀ q ∈ AliasWitness.edits, q.1 < 2^32 ∧ q.2 < 2^32 := by decide +kernel
    obtain ⟨c,safe,seen⟩ := edit_seed_for stable first room (fits p hit).1 (fits p hit).2
    exact ⟨c,normal,safe,seen⟩

theorem observations (member : e ∈ AliasWitness.observations) : Attained e :=
  observations_for live_stable guarded edges member

theorem realized : ∀ k ∈ AliasContract.catalog, ∃ s m,
    Domain host s none ∧ Witness host s none m 7 11 k := by
  have all : ∀ k ∈ AliasContract.catalog, ∃ e ∈ AliasWitness.observations,
      AliasContract.At 7 11 e k := by decide +kernel
  intro k mem
  obtain ⟨e,member,tag⟩ := all k mem
  obtain ⟨c,m,safe,seen⟩ := observations member
  obtain ⟨s,dom,run⟩ := lift safe seen
  obtain ⟨b,placed⟩ := OwnerPlacement.possible
  obtain ⟨v,actual,eq⟩ := run b placed LiveInstall.normal
  have hit := (LiveCertificate.snapshot placed dom.2).mp actual
  exact ⟨s,m,dom,(OwnerLoss.witness_iff placed hit).mpr (eq.symm ▸ tag)⟩

theorem exit_realized : ∀ k ∈ AliasExit.catalog, ∃ s m,
    Domain host s none ∧ ExitWitness host s none m 7 11 k := by
  have all : ∀ k ∈ AliasExit.catalog, ∃ e ∈ AliasWitness.observations,
      AliasExit.At 7 11 e k := by decide +kernel
  intro k mem
  obtain ⟨e,member,tag⟩ := all k mem
  obtain ⟨c,m,safe,seen⟩ := observations member
  obtain ⟨s,dom,run⟩ := lift safe seen
  obtain ⟨b,placed⟩ := OwnerPlacement.possible
  obtain ⟨v,actual,eq⟩ := run b placed LiveInstall.normal
  have hit := (LiveCertificate.snapshot placed dom.2).mp actual
  exact ⟨s,m,dom,(OwnerLoss.exit_witness_iff placed hit).mpr (eq.symm ▸ tag)⟩

theorem necessary (placed : Placed b) (o : Order) {labels : List AliasContract.Cause}
    (full : ∀ s pre m, Domain host s pre →
      (¬ ∃ v, Execution o host s pre m b v ∧ v.event = .returned 7 11 123) →
      ∃ k ∈ labels, Witness host s pre m 7 11 k) : 30 ≤ labels.length := by
  obtain ⟨_,_,old⟩ := baseline
  obtain ⟨_,previous,ret⟩ := old b placed o
  rw [← AliasContract.size.1]
  apply FiniteViews.cardinality AliasContract.size.2
  intro k mem
  obtain ⟨s,m,dom,w⟩ := realized k mem
  obtain ⟨_,run,_⟩ := (LiveCertificate.coverage placed o m).mp dom
  have known := (LiveCertificate.snapshot placed dom.2).mp run
  have fail := (LiveCertificate.pair_loss (m := m) placed placed o previous ret dom).mpr
    ⟨k,mem,w,fun _ => OwnerLoss.unique placed known w⟩
  obtain ⟨l,hit,other⟩ := full s none m dom fail
  exact (OwnerLoss.unique placed known w other).symm ▸ hit

theorem exit_necessary (placed : Placed b) (o : Order) {labels : List AliasExit.Cause}
    (full : ∀ s pre m, Domain host s pre →
      (¬ ∃ v x y, Execution o host s pre m b v ∧ v.event = .returned x y 123) →
      ∃ k ∈ labels, ExitWitness host s pre m 7 11 k) : 23 ≤ labels.length := by
  obtain ⟨_,_,old⟩ := baseline
  obtain ⟨_,previous,ret⟩ := old b placed o
  rw [← AliasExit.size.1]
  apply FiniteViews.cardinality AliasExit.size.2
  intro k mem
  obtain ⟨s,m,dom,w⟩ := exit_realized k mem
  obtain ⟨_,run,_⟩ := (LiveCertificate.coverage placed o m).mp dom
  have known := (LiveCertificate.snapshot placed dom.2).mp run
  have fail := (LiveCertificate.exit_loss (m := m) placed placed o previous ret dom).mpr
    ⟨k,mem,w,fun _ => OwnerLoss.exit_unique placed known w⟩
  obtain ⟨l,hit,other⟩ := full s none m dom fail
  exact (OwnerLoss.exit_unique placed known w other).symm ▸ hit

#print axioms data_stable
#print axioms replace
#print axioms baseline
#print axioms all_pairs
#print axioms realized
#print axioms exit_realized
#print axioms necessary
#print axioms exit_necessary

end AbiLean.LiveMinimum
