/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveRead
import AbiLean.LivePlan

/-!
# From freshly decoded tables to actual writes

A scheduler may reorder the writes of a completely resolved plan.
A lookup refusal preserves the canonical prefix and stops there.
The scheduler is fixed throughout a run. All identification of an
image, its requests and its exports in the loop uses the new decode.
-/
namespace AbiLean.LiveInstall
open LivePlan (Status)
open LiveRead (host provider guard)
open LiveLoop (Tape Run)
open AliasFiles (Host Base Primary Supplied Data)
open RelayFiles (File)
open OwnerPlacement (Bases Placed)
open OwnerFiles (Preload)
open DataMemory (Memory)
open DataPlan (Patch applyAll)

structure Order where
  arrange : List Patch → List Patch
  perm : ∀ xs, (arrange xs).Perm xs

def normal : Order := ⟨id,fun _ => .refl _⟩

def Order.plan (o : Order) (t : Tape Status) : Tape Status :=
  match t.stop with
  | .ready _ _ => ⟨o.arrange t.writes,t.stop⟩
  | _ => t

theorem Order.permutation (o : Order) (t : Tape Status) : (o.plan t).writes.Perm t.writes := by
  unfold Order.plan
  split
  · exact o.perm _
  · exact .refl _

theorem realizes {ps qs : List Patch} (perm : qs.Perm ps) :
    ∃ o : Order, o.arrange ps = qs := by
  refine ⟨⟨fun xs => if xs = ps then qs else xs,?_⟩,by simp⟩
  intro xs
  dsimp only
  split
  · subst xs; exact perm
  · exact .refl _

def single (o : Order) (u : Base) (d : Data) (b : Bases) (m : Memory) :
    Option (Tape Status) := do
  let v ← host u b m
  let i ← provider d.img b.owner m
  return o.plan (LivePlan.single v i b)

def dual (o : Order) (u : Base) (d t : Data) (b : Bases) (m : Memory) :
    Option (Tape Status) := do
  let v ← host u b m
  let i ← provider d.img b.owner m
  let j ← provider t.img b.extra m
  return o.plan (LivePlan.dual v i j b)

variable {h : Host} {u : Base} {d t : Data} {f g : File} {b : Bases}
  {o : Order} {ps : List Patch} {s : Status}

theorem single_fresh (base : Primary h u) (file : Supplied u f d)
    (ok : guard h (some f) none = true) (placed : Placed b) (o : Order)
    (front : List Patch) (sub : front ⊆ (o.plan (LivePlan.single u d b)).writes) :
    single o u d b (applyAll (LiveMap.single u d b.toBases) front) =
      some (o.plan (LivePlan.single u d b)) := by
  obtain ⟨app,data⟩ := (LiveRead.single_iff base file).mp ok
  have fits := (((LiveLayout.single u d b).subset
    (LivePlan.single_sub base file b)).perm (o.permutation _)).subset sub
  have maps := LiveMap.single_maps base file placed.1
  rw [single,LiveRead.readHost base file placed maps app fits,
    LiveRead.readOwner base file placed maps.owner data fits]
  rfl

theorem dual_fresh (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : guard h (some f) (some g) = true) (placed : Placed b) (o : Order)
    (front : List Patch) (sub : front ⊆ (o.plan (LivePlan.dual u d t b)).writes) :
    dual o u d t b (applyAll (OwnerPlacement.initial u d t b) front) =
      some (o.plan (LivePlan.dual u d t b)) := by
  obtain ⟨app,data,extra⟩ := (LiveRead.dual_iff base file pre).mp ok
  have fits := (((LiveLayout.dual u d t _ _ b).subset
    (LivePlan.dual_sub base file pre b)).perm (o.permutation _)).subset sub
  obtain ⟨maps,more⟩ := LiveMap.dual_maps base file pre placed
  rw [dual,LiveRead.readHost base file placed maps app fits,
    LiveRead.readOwner base file placed maps.owner data fits,
    LiveRead.readExtra base file pre placed more extra fits]
  rfl

def Single (o : Order) (u : Base) (d : Data) (b : Bases) :=
  Run (single o u d b) (LiveMap.single u d b.toBases) 0

def Dual (o : Order) (u : Base) (d t : Data) (b : Bases) :=
  Run (dual o u d t b) (OwnerPlacement.initial u d t b) 0

theorem single_iff (base : Primary h u) (file : Supplied u f d)
    (ok : guard h (some f) none = true) (placed : Placed b) :
    Single o u d b ps s ↔
      ps = (o.plan (LivePlan.single u d b)).writes ∧ s = (o.plan (LivePlan.single u d b)).stop :=
  LiveLoop.run_iff (single_fresh base file ok placed o)

theorem dual_iff (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : guard h (some f) (some g) = true) (placed : Placed b) :
    Dual o u d t b ps s ↔
      ps = (o.plan (LivePlan.dual u d t b)).writes ∧ s = (o.plan (LivePlan.dual u d t b)).stop :=
  LiveLoop.run_iff (dual_fresh base file pre ok placed o)

theorem single_finite (base : Primary h u) (file : Supplied u f d)
    (ok : guard h (some f) none = true) (placed : Placed b) (o : Order) :
    ¬ LiveLoop.Infinite (single o u d b) (LiveMap.single u d b.toBases) 0 :=
  (LiveLoop.run (single_fresh base file ok placed o)).finite

theorem dual_finite (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : guard h (some f) (some g) = true) (placed : Placed b) (o : Order) :
    ¬ LiveLoop.Infinite (dual o u d t b) (OwnerPlacement.initial u d t b) 0 :=
  (LiveLoop.run (dual_fresh base file pre ok placed o)).finite

end AbiLean.LiveInstall
