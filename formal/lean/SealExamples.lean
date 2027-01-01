/- SPDX-License-Identifier: Apache-2.0 -/
import SealGuard
import AbiLean.SealAtlas

/-!
# Each trace kind has a pinned raw deployment

The table of file facts is already checked against the individual ELF
files. Recover these facts from any successful parse of the corresponding
ordered search, before classifying its lookup decisions. A missing left
name can occur after either choice of provider for the right name.
-/
namespace AbiLean.SealExamples
open SealAtlas (Kind classify)
open SealDomain (parse)
open OwnerModel (Demand Offer Report offerOpt requireOf facts)
open OwnerWitness (Id Sample request file info dirs winner deployments)
open OwnerPlacement (Bases Placed)
open AliasWitness (host)
open PhaseData (Inputs)
open RelayFiles (File)
open AliasFiles (Base Data Primary)
open OwnerPath (Search select Chosen)

set_option maxHeartbeats 3000000
set_option maxRecDepth 60000

/-- Only the keys, required version and presence of an extra image
are needed. No diagnostic or expected trace is used as input. -/
def predict (r : Demand) (main extra : Option Offer) : Kind :=
  match main with
  | none => .absent
  | some d =>
    let a := extra.any fun t => decide (t.slot = r.a)
    let z := extra.any fun t => decide (t.peer = r.b)
    if r.version ≠ d.slot.version then .version
    else if z = false ∧ r.b ≠ d.peer then .peer
    else if a = false ∧ r.a ≠ d.slot then .slot z
    else if extra.isSome then .dual a z else .single

variable {b : Bases} {z : Nat} {i : Option Inputs} {s : Search} {c pre : Option File}
  {d t : Option Offer} {u : Base} {f : File} {lib : Data}

private theorem projected (ok : OwnerFiles.Leaf f lib)
    (h : offerOpt (some f) = some d) : ∃ x y, d = some (facts f lib x y) := by
  obtain ⟨x,y,words⟩ := ok.total
  rw [offerOpt,OwnerFiles.projected ok words,Option.map] at h
  exact ⟨x,y,(Option.some.inj h).symm⟩

private theorem requested (main : Primary host u) (pick : Chosen s u.need c) :
    requireOf u = request ∧ select s request.need = c := by
  have eq := Option.some.inj ((OwnerFiles.demand_iff.mpr ⟨u,main,rfl⟩).symm.trans
    OwnerWitness.client)
  exact ⟨eq,by rw [← eq]; exact OwnerPath.select_iff.mpr pick⟩

theorem prediction (parsed : parse host s pre b z = some i)
    (first : offerOpt (select s request.need) = some d)
    (other : offerOpt pre = some t) :
    classify i = predict request d t := by
  obtain ⟨sel,_⟩ := SealDomain.parse_iff.mp parsed
  cases sel with
  | absent main miss _ =>
    rw [(requested main miss).2,offerOpt] at first
    cases Option.some.inj first
    rfl
  | single main pick plain lib _ =>
    obtain ⟨eq,hit⟩ := requested main pick
    rw [hit] at first
    obtain ⟨x,y,rfl⟩ := projected (OwnerFiles.leaf lib) first
    rw [plain,offerOpt] at other
    cases Option.some.inj other
    rw [← eq]
    simp only [classify,SealLookup.choose,predict,Option.any_none,requireOf,facts]
    symm
    split
    · rfl
    split
    · rfl
    split <;> rfl
  | dual main pick early lib prior _ =>
    obtain ⟨eq,hit⟩ := requested main pick
    rw [hit] at first
    rw [early] at other
    obtain ⟨x,y,rfl⟩ := projected (OwnerFiles.leaf lib) first
    obtain ⟨v,w,rfl⟩ := projected prior.1 other
    rw [← eq]
    simp only [classify,SealLookup.choose,predict,Option.any_some,OwnerLink.left,
      OwnerLink.right,requireOf,facts]
    symm
    split
    · rfl
    split
    · rfl
    split <;> rfl

def kind (row : Sample) := predict request (info (winner row.1 row.2.1)) (info row.2.2.1)

theorem pinned (placed : Placed b) (debug : z < 2^64)
    {a l t : Id} {rs : List Report} (mem : (a,l,t,rs) ∈ deployments) :
    ∃ i, parse host (dirs a l) (file t) b z = some i ∧ classify i = kind (a,l,t,rs) := by
  obtain ⟨i,sel,ready⟩ := SealGuard.deployment placed debug mem
  have parsed := SealDomain.parse_iff.mpr ⟨sel,ready⟩
  exact ⟨i,parsed,prediction parsed (by rw [OwnerWitness.choose]; exact OwnerWitness.info_ok _)
    (OwnerWitness.info_ok _)⟩

/-- In the same order as the 24 deployments, including shadowed names
and earlier providers that do not satisfy either request. -/
def kinds : List Kind :=
  [.absent,.single,.single,.single,.version,.single,.slot false,.single,
   .peer,.peer,.dual true false,.dual false true,.dual true false,.dual true true,
   .dual false false,.dual false false,.dual true false,.dual false true,.dual true true,
   .peer,.slot true,.absent,.version,.peer]

theorem checked : deployments.map kind = kinds := by decide +kernel

theorem occurs (k : Kind) : k ∈ kinds := by
  cases k with
  | slot a => cases a <;> decide +kernel
  | dual a z => cases a <;> cases z <;> decide +kernel
  | _ => decide +kernel

theorem all_kinds (k : Kind) (placed : Placed b) (debug : z < 2^64) :
    ∃ s pre i, parse host s pre b z = some i ∧ classify i = k := by
  have hit := occurs k
  rw [← checked] at hit
  obtain ⟨⟨a,l,t,rs⟩,mem,rfl⟩ := List.mem_map.mp hit
  obtain ⟨_,raw,eq⟩ := pinned placed debug mem
  exact ⟨_,_,_,raw,eq⟩

#print axioms prediction
#print axioms checked
#print axioms all_kinds
end AbiLean.SealExamples
