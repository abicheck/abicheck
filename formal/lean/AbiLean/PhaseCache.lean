/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseFrame
import AbiLean.PhaseTags

/-!
# Filling the cache from adjusted PT_DYNAMIC and table reads

Each proposed initialization write is derived from a mapped row.
After all adjustments, normalization uses the actual new value, the
object base and the supplied debugger address. The first table lookup
then fills the cache even for records never revisited by the scheduler.
-/
namespace AbiLean.PhaseCache
open PhaseData PhaseFrame
open LiveSpace (Site base)
open OwnerPlacement (Bases)
open DataPlan (Patch applyAll)
open DataMemory (Memory)

def plan (x : Inputs) (b : Bases) (z : Nat) (m : Memory) :=
  List.flatten <$> (members x).mapM fun s =>
    PhaseTags.plan (image x s) (base b s) (debug z s) m

def decode (x : Inputs) (b : Bases) (z : Nat) (m : Memory) : Option Inputs := do
  let read := fun s => PhaseTags.refresh (image x s) (base b s) (debug z s) m
  let app ← read .app
  let left ← read .left
  let right ← read .right
  let owner ← read .owner
  let other : Option (Option AliasFiles.Data) := match x.extra with
    | none => some none
    | some t => (read .extra).map fun i => some {t with img := i}
  let extra ← other
  return ⟨{x.u with app,left,right},{x.d with img := owner},extra⟩

def prepare (x : Inputs) (b : Bases) (z : Nat) : Option (List Patch × Inputs) := do
  let m := initial x b
  let ps ← plan x b z m
  let adjusted := applyAll m ps
  let tags ← decode x b z adjusted
  let cache ← refresh tags b (fun _ => true) adjusted
  return (ps,cache)

variable {x : Inputs} {b : Bases} {z : Nat}

theorem plan_eq (ok : Safe x b z) :
    plan x b z (initial x b) = some (updates x b z) := by
  let f := fun s => PhaseTags.plan (image x s) (base b s) (debug z s) (initial x b)
  have go (ss : List Site) (sub : ss ⊆ members x) :
      ss.mapM f = some (ss.map (group x b z)) := by
    induction ss with
    | nil => rfl
    | cons s ss ih =>
      have mem := sub (List.mem_cons_self _ _)
      have hit : f s = some (group x b z s) := PhaseTags.plan_eq (ok.valid.tables mem).1
        (ok.valid.mapped ok.placed mem) (ok.local_ok mem).2
      rw [List.mapM_cons,hit,ih (fun _ m => sub (List.mem_cons_of_mem _ m))]
      rfl
  change List.flatten <$> (members x).mapM f = _
  rw [go _ (fun _ h => h),updates,List.flatMap_def]
  rfl

theorem decode_eq (ok : Safe x b z) :
    decode x b z (applyAll (initial x b) (updates x b z)) = some x := by
  have go (s : Site) (mem : s ∈ members x) :
      PhaseTags.refresh (image x s) (base b s) (debug z s)
        (applyAll (initial x b) (updates x b z)) = some (image x s) :=
    PhaseTags.restored (ok.valid.tables mem).1 (ok.valid.mapped ok.placed mem)
      (ok.local_ok mem).2 (ok.local_bytes mem _)
  simp only [decode,go .app (by simp [members]),go .left (by simp [members]),
    go .right (by simp [members]),go .owner (by simp [members]),bind,Option.some_bind]
  cases h : x.extra with
  | none => exact congrArg (fun t => some (Inputs.mk x.u x.d t)) h.symm
  | some t =>
    simp only [go .extra (by simp [members,h]),Option.map_some]
    simp only [image,h,Option.getD_some]
    exact congrArg (fun t => some (Inputs.mk x.u x.d t)) h.symm

theorem agree (ok : Safe x b z) (active : Site → Bool) :
    Agrees x b active (applyAll (initial x b) (updates x b z)) := by
  intro s mem _ w hw
  obtain ⟨bs,read⟩ := (ok.valid.tables mem).2 w hw
  rw [read]
  exact LiveMap.Maps.preserve (ok.valid.mapped ok.placed mem) read
    (ok.unaffected mem _ w hw)

theorem prepare_eq (ok : Safe x b z) :
    prepare x b z = some (updates x b z,x) := by
  simp only [prepare,plan_eq ok,bind,Option.some_bind,decode_eq ok,
    refresh_eq ok.valid (agree ok _)]
  <;> rfl

end AbiLean.PhaseCache
