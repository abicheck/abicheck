/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayLink

/-! Reordering DSO relocations preserves the successful store and stage.
The precise prefix on failure can depend on the order. -/
namespace AbiLean.RelayLink
open RelayPatch
open NeededBinding (Import Target matchesKey)

def Clean (w : World) := ∀ d, ((w.jobs d).imports.map Import.got).Nodup

variable {w : World} {s z : Schedule} {ps qs : List Write} {r : Request} {t : Target}

private theorem block_unique (clean : Clean w) (d : Owner) :
    ((w.block d).map Request.slot).Nodup := by
  have h := clean d
  rw [World.block,List.map_map]
  generalize (w.jobs d).imports = xs at *
  induction xs with
  | nil => simp
  | cons x xs ih =>
    obtain ⟨fresh,rest⟩ := List.nodup_cons.mp h
    apply List.nodup_cons.mpr
    refine ⟨?_,ih rest⟩
    intro hit
    obtain ⟨y,hy,eq⟩ := List.mem_map.mp hit
    exact fresh (List.mem_map.mpr ⟨y,hy,congrArg Prod.snd eq⟩)

private theorem blocks_unique (clean : Clean w) {ds : List Owner} (nodup : ds.Nodup) :
    ((ds.flatMap w.block).map Request.slot).Nodup := by
  induction ds with
  | nil => simp
  | cons d ds ih =>
    obtain ⟨fresh,rest⟩ := List.nodup_cons.mp nodup
    rw [List.flatMap_cons,List.map_append,List.Nodup,List.pairwise_append]
    refine ⟨block_unique clean d,ih rest,?_⟩
    intro x hx y hy eq
    obtain ⟨r,mem,rfl⟩ := List.mem_map.mp hx
    obtain ⟨_,_,rfl⟩ := List.mem_map.mp mem
    obtain ⟨r,mem,rfl⟩ := List.mem_map.mp hy
    obtain ⟨e,inTail,h⟩ := List.mem_flatMap.mp mem
    obtain ⟨_,_,rfl⟩ := List.mem_map.mp h
    have same : d = e := congrArg Prod.fst eq
    exact fresh (same.symm ▸ inTail)

theorem unique (clean : Clean w) (valid : ScheduleOK w s) :
    ((w.requests s).map Request.slot).Nodup := by
  have distinct := List.Perm.nodup_iff valid |>.mpr (NeededGraph.order_nodup _ _)
  apply blocks_unique clean
  clear valid
  induction s with
  | nil => simp
  | cons a s ih =>
    obtain ⟨fresh,rest⟩ := List.nodup_cons.mp distinct
    rw [List.map_cons,List.cons_append]
    exact List.nodup_cons.mpr ⟨by simp [fresh],ih rest⟩

theorem perm (left : ScheduleOK w s) (right : ScheduleOK w z) :
    (w.requests s).Perm (w.requests z) :=
  (((List.Perm.trans left (List.Perm.symm right)).map some).append_right [none]).flatMap_right w.block

theorem same_stage (left : ScheduleOK w s) (right : ScheduleOK w z) :
    stage (link w s) = stage (link w z) := by
  have iff (k) := (failure_iff left (k := k)).symm.trans (failure_iff right)
  cases h : stage (link w s) with
  | some k => exact ((iff k).mp h).symm
  | none =>
    cases h' : stage (link w z) with
    | none => rfl
    | some k => rw [(iff k).mpr h'] at h; cases h

theorem reorder (clean : Clean w) (left : ScheduleOK w s) (right : ScheduleOK w z)
    (ok : link w s = .ready ps) :
    ∃ qs, link w z = .ready qs ∧ ∀ mem, install mem ps = install mem qs := by
  obtain ⟨qs,other⟩ := (binding_iff right).mp ((binding_iff left).mpr ⟨ps,ok⟩)
  exact ⟨qs,other,confluent (ready_iff.mp ok).2.2 (ready_iff.mp other).2.2
    (unique clean left) (perm left right)⟩

def store (ps : List Write) := install (fun _ => none) ps

theorem slot_iff (clean : Clean w) (valid : ScheduleOK w s) (ok : link w s = .ready ps)
    (req : Requests w r) :
    store ps r.slot = some t ↔ DsoScope.First (matchesKey r.entry) w.targets t := by
  obtain ⟨u,win,hit⟩ := (ready_iff.mp ok).2.2.word (unique clean valid) (fun _ => none)
    ((requests_iff valid).mpr req)
  rw [store,hit,← DsoScope.pick_some,(DsoScope.pick_some _ _ _).mpr win]

theorem store_closed (ok : link w s = .ready ps) {loc}
    (hit : store ps loc = some t) : t ∈ w.targets := by
  suffices h : ∀ (xs : List Write) (mem : Store),
      (∀ a u, mem a = some u → u ∈ w.targets) →
      (∀ p ∈ xs, p.target ∈ w.targets) → install mem xs loc = some t → t ∈ w.targets by
    exact h ps _ (fun _ _ e => by cases e)
      (fun _ m => DsoScope.First.member _ ((ready_iff.mp ok).2.2.2 _ m)) hit
  intro xs
  induction xs with
  | nil => exact fun _ prior _ => prior loc t
  | cons p xs ih =>
    intro mem prior current h
    rw [install] at h
    refine ih _ ?_ (fun q m => current q (List.mem_cons_of_mem _ m)) h
    intro a u e
    split at e
    · cases e
      exact current _ (by simp)
    · exact prior _ _ e

end AbiLean.RelayLink
