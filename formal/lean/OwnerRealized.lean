/- SPDX-License-Identifier: Apache-2.0 -/
import OwnerWitness
import AbiLean.OwnerOrigin
import AbiLean.OwnerLoss

/-!
# Pinned directory orders and earlier definitions

Reduce one file at a time, then reason symbolically about the same
raw directories and all legal load addresses.
-/
namespace AbiLean.OwnerWitness
open OwnerModel
open OwnerPlacement (Bases Placed origin)
open OwnerPath (Search two select)
open OwnerCertificate (Execution)
open AliasWitness (host)
open PageModel (modes normal Mode)
open RelayFiles (File)
set_option maxRecDepth 60000
set_option maxHeartbeats 50000000

def dirs (a b : Id) := two request.need (file a) (file b)

/-- Only the seven primary files have the requested basename. -/
def named : Id → Id
  | .onlySlot | .onlyPeer | .beforeBoth | .beforeNeither | .beforeWrong => .absent
  | i => i

def winner (a b : Id) := if named a = .absent then named b else named a

theorem choose (a b : Id) :
    select (dirs a b) request.need = file (winner a b) := by
  have hit (i : Id) : OwnerPath.named request.need (file i) = file (named i) := by
    cases i <;> rfl
  rw [dirs,OwnerPath.two_select,hit,hit]
  cases a <;> rfl

def check (a b t : Id) := OwnerSearch.inspect host (dirs a b) (file t)

theorem reduce (a b t : Id) (m : Mode) :
    check a b t m = evaluate request (info (winner a b)) (info t) m := by
  simp [check,OwnerSearch.inspect,OwnerModel.inspect,bind,client,choose,info_ok]

abbrev Sample := Id × Id × Id × List Report
def response (s : Sample) := modes.map (check s.1 s.2.1 s.2.2.1)

/-- The 24 expected rows are checked against the inputs in actual search
order, including the files that a bad first match shadows. -/
theorem ordered : deployments.map response = deployments.map (fun x => x.2.2.2.map some) := by
  have eq (s : Sample) : response s = modes.map
      (evaluate request (info (winner s.1 s.2.1)) (info s.2.2.1)) :=
    List.map_congr_left fun m _ => reduce _ _ _ m
  rw [List.map_congr_left (fun s _ => eq s)]
  exact checked

theorem all_runs {b : Bases} (placed : Placed b) {a l t : Id} {rs : List Report}
    (mem : (a,l,t,rs) ∈ deployments) :
    OwnerCertificate.Runs host (dirs a l) (file t) b modes rs := by
  refine (OwnerCertificate.row_iff (h := host) (s := dirs a l) (pre := file t) placed modes rs).mp ?_
  have row := List.map_inj_left.mp ordered (a,l,t,rs) mem
  change modes.map (check a l t) = rs.map some at row
  exact row

theorem one {b : Bases} (placed : Placed b) {a l t : Id} {r : Report}
    (eq : evaluate request (info (winner a l)) (info t) normal = some r) :
    Execution host (dirs a l) (file t) normal b r :=
  (OwnerCertificate.projection (h := host) (s := dirs a l) (pre := file t) (m := normal) placed).mp ((reduce a l t normal).trans eq)

theorem order_matters {b : Bases} (placed : Placed b) :
    Execution host (dirs .wrongVersion .equal) none normal b ⟨none,.version⟩ ∧
    Execution host (OwnerPath.rev (dirs .wrongVersion .equal)) none normal b
      ⟨some ⟨false,false,12284,12284⟩,.returned 7 7 119⟩ := by
  refine ⟨one (t := .absent) placed (by decide +kernel),?_⟩
  refine (OwnerCertificate.projection (h := host) (s := OwnerPath.rev (dirs .wrongVersion .equal)) (pre := none) (m := normal) placed).mp ?_
  have rev : OwnerSearch.inspect host (OwnerPath.rev (dirs .wrongVersion .equal)) none normal = check .equal .wrongVersion .absent normal := by
    simp [OwnerSearch.inspect,check,bind,client,dirs,OwnerPath.two_rev,file]
  rw [rev]
  exact (reduce .equal .wrongVersion .absent normal).trans (by decide +kernel)

theorem rescue {b : Bases} (placed : Placed b) :
    Execution host (dirs .missingBoth .equal) (file .onlySlot) normal b ⟨none,.missingPeer⟩ ∧
    Execution host (dirs .missingBoth .equal) (file .onlyPeer) normal b ⟨none,.missingSlot⟩ ∧
    Execution host (dirs .missingBoth .equal) (file .beforeBoth) normal b
      ⟨some ⟨true,true,12284,12288⟩,.returned 8 251 123⟩ ∧
    Execution host (dirs .wrongVersion .equal) (file .beforeBoth) normal b ⟨none,.version⟩ ∧
    Execution host (dirs .absent .absent) (file .beforeBoth) normal b ⟨none,.dependency⟩ := by
  exact ⟨one placed (by decide +kernel),one placed (by decide +kernel),
    one placed (by decide +kernel),one placed (by decide +kernel),one placed (by decide +kernel)⟩

def hidden (a l t : Id) := OwnerProbes.events (check a l t)

/-- Even the complete nine-mode event table cannot identify sharing. -/
theorem collision :
    hidden .equal .disjoint .absent = hidden .equal .disjoint .onlySlot := by
  apply funext
  apply (OwnerProbes.two_iff (OwnerProbes.classify_path _ _ _)
    (OwnerProbes.classify_path _ _ _)).mpr
  change hidden .equal .disjoint .absent normal = hidden .equal .disjoint .onlySlot normal ∧
    hidden .equal .disjoint .absent AliasProbes.boundary =
      hidden .equal .disjoint .onlySlot AliasProbes.boundary
  unfold hidden OwnerProbes.events
  simp only [reduce]
  decide +kernel

def Shared (b : Bases) (q : Route) := origin b q.a + q.p = origin b q.z + q.q

/-- No classifier on these event tables, even a noncomputable one, can
recover the equality of physical operand addresses for all deployments. -/
theorem no_detector {b : Bases} (placed : Placed b) :
    ¬ ∃ classify : (Mode → Option AliasModel.Event) → Prop,
      ∀ a l t q x y, Execution host (dirs a l) (file t) normal b
        ⟨some q,AliasModel.success x y⟩ → (classify (hidden a l t) ↔ Shared b q) := by
  rintro ⟨test,decides⟩
  have shared := decides .equal .disjoint .absent ⟨false,false,12284,12284⟩ 7 7
    (one placed (by decide +kernel))
  have split := decides .equal .disjoint .onlySlot ⟨true,false,12284,12284⟩ 7 7
    (one placed (by decide +kernel))
  rw [collision] at shared
  have same := split.mp (shared.mpr rfl)
  have sites := (OwnerJoint.address_iff (a := true) (z := false) (p := 12284)
    (q := 12284) placed (by decide) (by decide)).mp same
  cases sites.1

theorem split_values {b : Bases} (placed : Placed b) :
    Execution host (dirs .aliased .equal) (file .onlySlot) normal b
      ⟨some ⟨true,false,12284,12284⟩,AliasModel.success 7 13⟩ ∧
    ∀ s pre m a p, ¬ Execution host s pre m b
      ⟨some ⟨a,a,p,p⟩,AliasModel.success 7 13⟩ := by
  refine ⟨one placed (by decide +kernel),?_⟩
  intro s pre m a p run
  obtain ⟨q,path,ok⟩ := OwnerOrigin.compatible placed run rfl
  cases Option.some.inj path
  simp [OwnerJoint.Compatible,AliasBytes.same] at ok

theorem compensated {b : Bases} (placed : Placed b) :
    Execution host (dirs .disjoint .equal) (file .absent) normal b
      ⟨some ⟨false,false,12284,12288⟩,.returned 7 11 123⟩ ∧
    Execution host (dirs .disjoint .equal) (file .beforeBoth) normal b
      ⟨some ⟨true,true,12284,12288⟩,.returned 8 251 123⟩ ∧
    OwnerLoss.Witness host (dirs .disjoint .equal) (file .beforeBoth) normal 7 11 (.fieldA 0) ∧
    ¬ ∃ k, OwnerLoss.ExitWitness host (dirs .disjoint .equal) (file .beforeBoth) normal 7 11 k := by
  have hit : Execution host (dirs .disjoint .equal) (file .beforeBoth) normal b
      ⟨some ⟨true,true,12284,12288⟩,.returned 8 251 123⟩ := one placed (by decide +kernel)
  refine ⟨one placed (by decide +kernel),hit,
    (OwnerLoss.witness_iff placed hit).mpr (by decide +kernel),?_⟩
  rintro ⟨k,bad⟩
  have ev := (OwnerLoss.exit_witness_iff placed hit).mp bad
  cases k <;> first | exact ev | exact ev rfl

/-- Compare editable deployments with equal offsets. Only the extra
provider changes. Each fixed choice preserves the
return widths and the linkage metadata of the two input images. -/
def Capacity (g : File) (a z : Bool) (n : Nat) :=
  ∃ u f d t, AliasFiles.Primary host u ∧ AliasWitness.equal = some f ∧
    AliasFiles.Supplied u f d ∧ OwnerFiles.Preload u g t ∧
    OwnerLink.Ready u d t a z ∧ (OwnerPlacement.pick d t a).p = 12284 ∧
    (OwnerPlacement.pick d t z).q = 12284 ∧ OwnerJoint.Exact u d t a z n

private theorem count {g : File} {a z : Bool}
    (hit : OwnerModel.inspect host AliasWitness.equal (some g) normal =
      some ⟨some ⟨a,z,12284,12284⟩,AliasModel.success 7 7⟩)
    (edit : AliasWitness.equal.any (fun f => AliasEdit.editable f.2 4096) = true)
    (extra : AliasEdit.editable g.2 4096 = true) :
    Capacity g a z (2^(8*OwnerJoint.width a z 12284 12284)) := by
  obtain ⟨b,placed⟩ := OwnerPlacement.possible
  have sel := (OwnerCertificate.selected_iff placed).mp hit
  generalize used : AliasWitness.equal = c at sel edit ⊢
  generalize report : Report.mk (some ⟨a,z,12284,12284⟩) (AliasModel.success 7 7) = r at sel
  cases sel with
  | absent => cases report
  | single _ _ no => contradiction
  | dual base found loaded file pre run =>
    subst r
    cases Option.some.inj loaded
    rcases run with ⟨_,bad⟩ | ⟨_,bad⟩ | ⟨_,bad⟩ | ⟨i,j,ps,ok,_,path,_⟩
    · cases bad
    · cases bad
    · cases bad
    simp only [OwnerDual.route,Option.some.injEq,Route.mk.injEq] at path
    obtain ⟨rfl,rfl,hp,hq⟩ := path
    rw [found] at edit
    have sharp := OwnerJoint.exact_count base file pre ok (cut := 4096) edit extra
    rw [← hp,← hq] at sharp
    exact ⟨_,_,_,_,base,used.trans found,file,pre,ok,hp.symm,hq.symm,sharp⟩

theorem sharp :
    Capacity beforeNeither false false (2^32) ∧ Capacity onlySlot true false (2^64) := by
  have ed : AliasWitness.equal.any (fun f => AliasEdit.editable f.2 4096) = true :=
    by decide +kernel
  have base := info_ok .equal
  change offerOpt AliasWitness.equal = some (some equalFacts) at base
  constructor
  · apply count _ ed (by decide +kernel)
    simp only [OwnerModel.inspect,bind,client,base,Option.some_bind]
    rw [show offerOpt (some beforeNeither) = some (some beforeNeitherFacts) from info_ok .beforeNeither]
    rfl
  · apply count _ ed (by decide +kernel)
    simp only [OwnerModel.inspect,bind,client,base,Option.some_bind]
    rw [show offerOpt (some onlySlot) = some (some onlySlotFacts) from info_ok .onlySlot]
    rfl

#print axioms all_runs
#print axioms no_detector
#print axioms split_values
#print axioms compensated
#print axioms sharp
end AbiLean.OwnerWitness
