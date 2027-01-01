/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayFiles

/-!
# Resolving requesters and checking each tail transfer

The declarative store is specified at every location by a reachable
request and the first matching provider. It is independent of the order
of relocation and does not postulate that a successful store exists.
-/
namespace AbiLean.RelayFiles
open GnuImage (Raw read)
open DsoScope (First pick_some)
open NeededBinding (Target Import Definition matchesKey)
open NeededMachine (Leaf caller reader relative)
open RelayLink RelayPatch RelayWalk

def Resolved (i : Input) (m : Store) : Prop :=
  Binds i.world ∧ ∀ k t, m k = some t ↔
    ∃ r, Requests i.world r ∧ r.slot = k ∧ First (matchesKey r.entry) i.world.targets t

def Start (i : Input) (m : Store) (f : Frame) (a b : Target) : Prop :=
  i.client.imports = [f.left,f.right] ∧ Caller i.app f ∧
  m (none,f.left.got) = some a ∧ m (none,f.right.got) = some b

/-- A terminal instruction pair or two consecutive tail jumps. The
requester's slot and the destination refer to different object images. -/
inductive Transfer (i : Input) (ptr : Nat) (m : Store) (t : Target) : Edge Target Nat → Prop
  | stop {d off width value}
      (owner : First (matchesName t.owner) i.libs d) (ordinary : d.task = none)
      (body : Leaf (read i.app) (read d.img) ptr t.sym.value t.sym.size off width value) :
      Transfer i ptr m t (.stop value)
  | next {d q r plt u}
      (owner : First (matchesName t.owner) i.libs d) (relay : d.task = some (q,r))
      (body : Tail d.img t.sym r plt) (slot : m (some t.owner,r.got) = some u) :
      Transfer i ptr m t (.next u)

variable {raw : Raw} {fs : List File} {i : Input} {f : Frame} {m : Store}
  {s : Schedule} {ps : List Write} {t u a b : Target} {ptr x : Nat} {e : Edge Target Nat}
  {img app : GnuImage.Image} {sym : Definition} {r : Import}

theorem resolved (valid : Inputs raw fs i) (schedule : ScheduleOK i.world s)
    (ready : link i.world s = .ready ps) : Resolved i (store ps) := by
  refine ⟨(binding_iff schedule).mpr ⟨_,ready⟩,?_⟩
  intro k t
  have plan := (ready_iff.mp ready).2.2
  constructor
  · intro hit
    have inside : k ∈ (i.world.requests s).map Request.slot := by
      apply Classical.byContradiction
      intro outside
      rw [← plan.slots] at outside
      rw [store,frame _ outside] at hit
      cases hit
    obtain ⟨r,mem,rfl⟩ := List.mem_map.mp inside
    have req := (requests_iff schedule).mp mem
    exact ⟨r,req,rfl,(slot_iff valid.clean schedule ready req).mp hit⟩
  · rintro ⟨r,req,rfl,win⟩
    exact (slot_iff valid.clean schedule ready req).mpr win

theorem Resolved.unique {n : Store} (left : Resolved i m) (right : Resolved i n) : m = n := by
  funext k
  have iff (t) := (left.2 k t).trans (right.2 k t).symm
  cases hit : m k with
  | some t => exact ((iff t).mp hit).symm
  | none =>
    cases other : n k with
    | none => rfl
    | some t => rw [(iff t).mpr other] at hit; cases hit

theorem resolved_iff (valid : Inputs raw fs i) (schedule : ScheduleOK i.world s) :
    Resolved i m ↔ ∃ ps, link i.world s = .ready ps ∧ m = store ps := by
  constructor
  · intro h
    obtain ⟨ps,ok⟩ := (binding_iff schedule).mp h.1
    exact ⟨ps,ok,h.unique (resolved valid schedule ok)⟩
  · rintro ⟨_,ok,rfl⟩
    exact resolved valid schedule ok

theorem Resolved.target (bound : Resolved i m) {k} (hit : m k = some t) : t ∈ i.world.targets := by
  obtain ⟨_,_,_,first⟩ := (bound.2 k t).mp hit
  exact First.member _ first

theorem decode_iff : decode i = some f ↔
    i.client.imports = [f.left,f.right] ∧ Caller i.app f := by
  constructor
  · intro ok
    unfold decode at ok
    split at ok
    · rename_i a b h
      obtain ⟨_,_,rest⟩ := Option.bind_eq_some.mp ok
      split at rest <;> try contradiction
      obtain ⟨_,_,rest⟩ := Option.bind_eq_some.mp rest
      split at rest <;> try contradiction
      obtain ⟨_,_,rest⟩ := Option.bind_eq_some.mp rest
      split at rest <;> try contradiction
      obtain ⟨spec,eq⟩ := Option.ite_none_right_eq_some.mp rest
      cases eq
      exact ⟨h,spec⟩
    · contradiction
  · rintro ⟨imports,spec⟩
    have lea := spec.1.1
    have callA := spec.1.2.1
    have callB := spec.2.1.2.1
    change caller (read i.app) (i.app.entry+22) = some (.call f.pltB) at callB
    simp only [decode,imports,lea,callA,callB,bind,Option.bind,if_pos spec]

theorem forward_iff : forward img sym r = true ↔ ∃ plt, Tail img sym r plt := by
  constructor
  · unfold forward
    split
    · intro h; contradiction
    · exact fun ok => ⟨_,of_decide_eq_true ok⟩
  · rintro ⟨plt,body⟩
    simp only [forward,body.2.2.1,decide_eq_true body]

theorem load_iff : load app ptr img sym = some x ↔
    ∃ off width, Leaf (read app) (read img) ptr sym.value sym.size off width x := by
  constructor
  · intro ok
    obtain ⟨_,_,rest⟩ := Option.bind_eq_some.mp ok
    split at rest <;> try contradiction
    obtain ⟨_,_,answer⟩ := Option.bind_eq_some.mp rest
    obtain ⟨body,eq⟩ := Option.ite_none_right_eq_some.mp answer
    cases eq
    exact ⟨_,_,body⟩
  · rintro ⟨off,width,body⟩
    simp only [load,body.1,body.2.2.1,bind,Option.bind,if_pos body]

theorem step_iff : step i ptr m t = some e ↔ Transfer i ptr m t e := by
  constructor
  · intro ok
    obtain ⟨d,hit,rest⟩ := Option.bind_eq_some.mp ok
    have owner := (pick_some _ _ _).mp hit
    cases h : d.task with
    | none =>
      rw [h] at rest
      obtain ⟨x,got,eq⟩ := Option.bind_eq_some.mp rest
      cases eq
      obtain ⟨_,_,body⟩ := load_iff.mp got
      exact .stop owner h body
    | some p =>
      obtain ⟨q,r⟩ := p
      rw [h] at rest
      simp only [guard,bind,Option.bind_eq_some,pure,Alternative.failure] at rest
      obtain ⟨_,cond,u,word,eq⟩ := rest
      split at cond <;> try contradiction
      rename_i jump
      obtain ⟨_,body⟩ := forward_iff.mp jump
      cases eq
      exact .next owner h body word
  · intro spec
    cases spec with
    | stop owner ordinary body =>
      simp [step,Input.find,(pick_some _ _ _).mpr owner,ordinary,load_iff.mpr ⟨_,_,body⟩]
    | next owner relay body slot =>
      simp [step,Input.find,(pick_some _ _ _).mpr owner,relay,forward_iff.mpr ⟨_,body⟩,slot,guard]

theorem scope_of_start (bound : Resolved i m) (mem : t ∈ i.world.targets) :
    InScope i.world.targets (step i ptr m) t := by
  intro u path
  induction path with
  | refl => exact mem
  | next h _ ih =>
    cases step_iff.mp h with
    | next _ _ _ hit => exact ih (bound.target hit)

end AbiLean.RelayFiles
