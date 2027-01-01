/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScope

/-!
# Any number of eager function imports in an ordered scope

The caller's version requirements and the lookup key of each relocation
are different obligations. A version requirement names one dependency.
A versioned symbol can be supplied by any matching object in scope.
-/
namespace AbiLean.NeededBinding
open DsoLoad (Bytes)
open DsoScope (pick pick_some pick_none First)
open DsoCall (Words relocate)

structure Key where
  name : Bytes
  version : Bytes
  deriving DecidableEq, Repr

structure Definition where
  key : Key
  value : Nat
  size : Nat
  deriving DecidableEq, Repr

structure Library where
  name : Bytes
  needed : List Bytes
  versions : List Bytes
  symbols : List Definition
  deriving DecidableEq, Repr

structure Requirement where
  owner : Bytes
  version : Bytes
  deriving DecidableEq, Repr

structure Import where
  key : Key
  got : Nat
  deriving DecidableEq, Repr

structure Client where
  needed : List Bytes
  requirements : List Requirement
  imports : List Import
  deriving DecidableEq, Repr

structure Target where
  owner : Bytes
  sym : Definition
  deriving DecidableEq, Repr

structure Patch where
  request : Import
  target : Target
  deriving DecidableEq, Repr

def scope (libs : List Library) : List Target :=
  libs.flatMap (fun lib => lib.symbols.map (Target.mk lib.name))

def matchesKey (r : Import) (t : Target) : Prop := t.sym.key = r.key
instance (r : Import) : DecidablePred (matchesKey r) := fun _ => by unfold matchesKey; infer_instance

def HasSymbol (ts : List Target) (r : Import) : Prop :=
  ∃ t ∈ ts, matchesKey r t

instance (ts : List Target) (r : Import) : Decidable (HasSymbol ts r) := by
  unfold HasSymbol
  infer_instance

/-- A functional implementation traverses the relocation list once. -/
def resolve (ts : List Target) : List Import → Except Import (List Patch)
  | [] => .ok []
  | r :: rs =>
    match pick (matchesKey r) ts with
    | none => .error r
    | some t =>
      match resolve ts rs with
      | .error miss => .error miss
      | .ok ps => .ok (⟨r,t⟩ :: ps)

/-- Simultaneous constraints on the complete patch list. They do not
prescribe traversal of the relocation vector or a machine write order. -/
def Plan (ts : List Target) (rs : List Import) (ps : List Patch) : Prop :=
  ps.map Patch.request = rs ∧ ∀ p ∈ ps, First (matchesKey p.request) ts p.target

variable {ts : List Target} {rs : List Import} {ps : List Patch} {r : Import}

theorem resolve_ok : resolve ts rs = .ok ps ↔ Plan ts rs ps := by
  constructor
  · induction rs generalizing ps with
    | nil =>
      intro h
      cases h
      exact ⟨rfl,by simp⟩
    | cons x xs ih =>
      intro h
      rw [resolve] at h
      cases hit : pick (matchesKey x) ts with
      | none => simp [hit] at h
      | some t =>
        cases tail : resolve ts xs with
        | error e => simp [hit,tail] at h
        | ok rest =>
          rw [hit,tail] at h
          cases h
          obtain ⟨keys,body⟩ := ih tail
          exact ⟨congrArg (List.cons x) keys, by
            intro p mem
            rcases List.mem_cons.mp mem with rfl | later
            · exact (pick_some _ _ _).mp hit
            · exact body p later⟩
  · rintro ⟨rfl,all⟩
    induction ps with
    | nil => rfl
    | cons p ps ih =>
      have first := (pick_some _ _ _).mpr (all p (List.mem_cons_self _ _))
      have tail := ih (fun q h => all q (List.mem_cons_of_mem _ h))
      rw [List.map_cons,resolve,first,tail]

theorem resolve_error : resolve ts rs = .error r ↔ First (fun x => ¬ HasSymbol ts x) rs r := by
  have miss (x : Import) : pick (matchesKey x) ts = none ↔ ¬ HasSymbol ts x := by
    simp [pick_none,HasSymbol]
  have decision : resolve ts rs = .error r ↔
      pick (fun x => ¬ HasSymbol ts x) rs = some r := by
    induction rs with
    | nil => simp [resolve,pick]
    | cons x xs ih =>
      rw [resolve,pick]
      cases h : pick (matchesKey x) ts with
      | none => simp [(miss x).mp h]
      | some t =>
        have yes : HasSymbol ts x := by
          obtain ⟨pre,post,eq,_,ok⟩ := (pick_some _ _ _).mp h
          exact ⟨t,by simp [eq],ok⟩
        cases rest : resolve ts xs <;> simp [yes,← ih,rest]
  exact decision.trans (pick_some _ _ _)

theorem resolve_total :
    (∃ ps, resolve ts rs = .ok ps) ↔ ∀ r ∈ rs, HasSymbol ts r := by
  constructor
  · rintro ⟨ps,h⟩
    obtain ⟨rfl,body⟩ := resolve_ok.mp h
    intro x hx
    obtain ⟨p,mem,rfl⟩ := List.mem_map.mp hx
    have win := body p mem
    exact ⟨_,First.member _ win,by obtain ⟨_,_,_,_,ok⟩ := win; exact ok⟩
  · intro all
    cases h : resolve ts rs with
    | ok ps => exact ⟨_,rfl⟩
    | error bad =>
      have first := resolve_error.mp h
      have mem := First.member _ first
      obtain ⟨_,_,_,_,missing⟩ := first
      exact (missing (all bad mem)).elim

abbrev Biases := Bytes → Nat

def address (bias : Biases) (t : Target) : Nat := bias t.owner + t.sym.value

/-- Apply actual word updates in relocation order. -/
def install (bias : Biases) (initial : Words) : List Patch → Words
  | [] => initial
  | p :: rest => install bias
      (relocate initial p.request.got (bias p.target.owner) p.target.sym.value) rest

def slots (ps : List Patch) : List Nat := ps.map (fun p => p.request.got)

theorem untouched (bias : Biases) (initial : Words) (a : Nat) (miss : a ∉ slots ps) :
    install bias initial ps a = initial a := by
  induction ps generalizing initial with
  | nil => rfl
  | cons p ps ih =>
    simp only [slots,List.map_cons,List.mem_cons,not_or] at miss
    rw [install,ih _ miss.2,relocate,if_neg miss.1]

theorem installed (bias : Biases) (initial : Words) (unique : (slots ps).Nodup)
    {p : Patch} (mem : p ∈ ps) :
    install bias initial ps p.request.got = some (address bias p.target) := by
  induction ps generalizing initial with
  | nil => cases mem
  | cons q ps ih =>
    obtain ⟨fresh,tail⟩ := List.nodup_cons.mp unique
    rw [install]
    rcases List.mem_cons.mp mem with rfl | later
    · rw [untouched _ _ _ fresh,relocate,if_pos rfl]; rfl
    · exact ih _ tail later

theorem install_perm (bias : Biases) (initial : Words) (unique : (slots ps).Nodup)
    {qs : List Patch} (perm : ps.Perm qs) :
    install bias initial ps = install bias initial qs := by
  have loc : (slots ps).Perm (slots qs) := perm.map _
  funext a
  by_cases h : a ∈ slots ps
  · obtain ⟨p,mem,rfl⟩ := List.mem_map.mp h
    exact (installed bias initial unique mem).trans
      (installed bias initial (loc.nodup_iff.mp unique) (perm.mem_iff.mp mem)).symm
  · rw [untouched _ _ _ h,untouched _ _ _ (fun mem => h (loc.mem_iff.mpr mem))]

theorem Plan.got (plan : Plan ts rs ps) (unique : (rs.map Import.got).Nodup)
    (bias : Biases) (initial : Words) (req : r ∈ rs) :
    ∃ t, First (matchesKey r) ts t ∧ install bias initial ps r.got = some (address bias t) := by
  obtain ⟨rfl,body⟩ := plan
  obtain ⟨p,mem,rfl⟩ := List.mem_map.mp req
  rw [List.map_map] at unique
  exact ⟨_,body p mem,installed bias initial unique mem⟩

end AbiLean.NeededBinding
