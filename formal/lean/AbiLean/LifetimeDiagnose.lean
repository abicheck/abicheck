/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeInterval

/-!
# Compute a local witness and suppress cancellations

Use only replayed machine states. No claimed read result, cause tag
or position enters the decision. The empty answer has a meaning here
only on a checked history.
-/
namespace AbiLean.LifetimeDiagnose
open LifetimeVM
open LifetimeRules (Step Run step_iff run_iff)
open LifetimeChange (Cause Effect Last Stable Witness mapKind)
open LifetimeInterval (Explains interval)

def tag (s : State UInt8) (x : Nat) : Action → Option Cause
  | .map .. => some (mapKind s x)
  | .unmap .. => some .unmap
  | .write .. => some .fileWrite
  | .store .. => some .privateStore
  | _ => none

abbrev Input := Atom → UInt8

def scan (size : Sizes) (v : Input) (x : Nat) (s : State UInt8) :
    List Action → Option (Nat × Cause)
  | [] => none
  | op :: xs => do
    let t ← step size v s op
    match scan size v x t xs with
    | some (i,k) => some (i+1,k)
    | none =>
      if peek t x = peek s x then none else (tag s x op).map (0,·)

def diagnose (size : Sizes) (v : Input) (x : Nat) (s : State UInt8) (xs : List Action) :
    Option (Nat × Cause) := do
  let t ← run size v s xs
  if peek t x = peek s x then none else scan size v x s xs

def locate (size : Sizes) (v : Input) (x : Nat) (before segment : List Action) :=
  (run size v (initial v) before).bind (fun s => diagnose size v x s segment)

variable {size : Sizes} {v : Input} {x i : Nat} {k : Cause} {a : Option UInt8}
  {s t u : State UInt8} {xs before between : List Action} {op : Action}

theorem tagged (hit : Effect v s x op k a) : tag s x op = some k := by
  cases op <;> first | exact hit.2.elim | exact congrArg some hit.2.1.symm

theorem quiet (ok : Stable size v x s xs t) : scan size v x s xs = none := by
  induction ok with
  | nil => rfl
  | @cons s t u op xs one absent tail ih =>
    have eq : peek t x = peek s x := by
      apply Classical.byContradiction
      intro ne
      obtain ⟨k,a,hit⟩ := (LifetimeChange.effective one).mp ne
      exact absent k a hit
    simp [scan,step_iff.mpr one,ih,eq]

theorem last (ok : Last size v x s xs t i k a) : scan size v x s xs = some (i,k) := by
  induction ok with
  | here one hit tail =>
    simp [scan,step_iff.mpr one,quiet tail,hit.result one,hit.1,tagged hit]
  | later one tail ih => simp [scan,step_iff.mpr one,ih]

theorem exact_iff (r : Run size v s xs t) :
    diagnose size v x s xs = some (i,k) ↔ Witness size v x s xs t i k := by
  simp only [diagnose,run_iff.mpr r,bind,Option.bind]
  by_cases eq : peek t x = peek s x
  · rw [if_pos eq]
    exact ⟨fun no => (nomatch no),fun w => (w.changed eq).elim⟩
  · rw [if_neg eq]
    obtain ⟨j,l,_,w,_⟩ := (LifetimeChange.change_iff r).mp eq
    have copy := w
    obtain ⟨a,hit,_⟩ := copy
    rw [last hit]
    constructor
    · intro same
      cases Option.some.inj same
      exact w
    · intro other
      obtain ⟨rfl,rfl⟩ := w.unique other
      rfl

theorem locate_iff :
    locate size v x before (interval x between) = some (i,k) ↔
      Explains size v x before between i k := by
  constructor
  · intro pass
    obtain ⟨s,pre,ok⟩ := Option.bind_eq_some.mp pass
    obtain ⟨t,seg,_⟩ := Option.bind_eq_some.mp ok
    exact ⟨s,t,run_iff.mp pre,run_iff.mp seg,(exact_iff (run_iff.mp seg)).mp ok⟩
  · rintro ⟨s,t,pre,seg,w⟩
    exact Option.bind_eq_some.mpr ⟨s,run_iff.mpr pre,(exact_iff seg).mpr w⟩

open LifetimeRules (Reads addresses)

/-- The exact zero-based slices used by the archive checker. -/
theorem slice {l h : Nat} (lt : l < h) (first : xs[l]? = some (.read x))
    (second : xs[h]? = some (.read x)) :
    ∃ mid, (xs.drop l).take (h+1-l) = interval x mid ∧
      xs = xs.take l ++ (interval x mid ++ xs.drop (h+1)) ∧
      (addresses (xs.take h)).length =
        (addresses (xs.take l)).length + ((addresses mid).length + 1) := by
  let mid := (xs.drop (l+1)).take (h-(l+1))
  have a : (xs.drop l).take (h-l) = .read x :: mid := by
    obtain ⟨le,eq⟩ := List.getElem?_eq_some_iff.mp first
    rw [List.drop_eq_getElem_cons le,eq,show h-l = (h-(l+1))+1 by omega]
    rfl
  have b : (xs.drop l).take (h+1-l) = interval x mid := by
    rw [show h+1-l = h-l+1 by omega,List.take_add_one,a,List.getElem?_drop,
      Nat.add_sub_cancel' (by omega),second]
    rfl
  refine ⟨mid,b,?_,?_⟩
  · rw [← b,← show (xs.drop l).drop (h+1-l) = xs.drop (h+1) by
      rw [List.drop_drop,Nat.add_sub_cancel' (by omega)]]
    rw [List.take_append_drop,List.take_append_drop]
  · have decomp : xs.take h = xs.take l ++ .read x :: mid := by
      simpa only [Nat.add_sub_cancel' (Nat.le_of_lt lt),a] using List.take_add xs l (h-l)
    rw [decomp]
    simp [addresses]

theorem pair_iff {l h : Nat} {out : List (Option UInt8)}
    (r : Reads size v (initial v) xs t out)
    (lt : l < h) (first : xs[l]? = some (.read x)) (second : xs[h]? = some (.read x)) :
    out[(addresses (xs.take h)).length]? ≠ out[(addresses (xs.take l)).length]? ↔
      ∃ i k, locate size v x (xs.take l) ((xs.drop l).take (h+1-l)) = some (i,k) := by
  obtain ⟨mid,cut,split,idx⟩ := slice lt first second
  rw [split] at r
  rw [idx,cut,LifetimeInterval.exact_iff r]
  constructor
  · rintro ⟨i,k,_,w,_⟩
    exact ⟨i,k,locate_iff.mpr w⟩
  · rintro ⟨i,k,found⟩
    have hit := locate_iff.mp found
    exact ⟨i,k,LifetimeChange.complete k,hit,fun _ _ => LifetimeInterval.unique hit⟩

theorem quiet_iff (r : Run size v s xs t) :
    scan size v x s xs = none ↔ Stable size v x s xs t := by
  constructor
  · intro silent
    rcases LifetimeChange.classify r x with stable | ⟨_,_,_,hit⟩
    · exact stable
    · rw [last hit] at silent
      contradiction
  · exact quiet

theorem restored_iff (r : Run size v s xs t) :
    diagnose size v x s xs = none ∧ scan size v x s xs ≠ none ↔
      ∃ j l, Last size v x s xs t j l (peek s x) := by
  constructor
  · rintro ⟨same,hit⟩
    have eq : peek t x = peek s x := by
      apply Classical.byContradiction
      intro ne
      obtain ⟨_,_,_,w,_⟩ := (LifetimeChange.change_iff r).mp ne
      rw [(exact_iff r).mpr w] at same
      contradiction
    exact ((LifetimeChange.same_iff r).mp eq).resolve_left (mt quiet hit)
  · rintro ⟨i,k,h⟩
    simp [diagnose,run_iff.mpr r,h.result,last h]

end AbiLean.LifetimeDiagnose
