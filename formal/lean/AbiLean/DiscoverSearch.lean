/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerPath

/-!
# Observable attempts of a frozen directory search

A trace records every visited directory, including repeated misses.
The first object found ends the search before any validation of its
contents. The empty trace is a genuine miss. The winner is a directory
identifier, which need not be the first directory spelling that would
yield the same object under another order.
-/
namespace AbiLean.DiscoverSearch
open OwnerPath (Search Hit Miss Chosen select probe probe_iff select_iff)
open DsoLoad (Bytes)
open RelayFiles (File)

abbrev Attempt := Nat × Option File

private def scan (test : Nat → Option File) : List Nat → List Attempt
  | [] => []
  | dir :: rest =>
    match test dir with
    | none => (dir,none) :: scan test rest
    | some f => [(dir,some f)]

def attempts (s : Search) (need : Bytes) : List Attempt :=
  scan (probe s need) s.order

def winner (s : Search) (need : Bytes) : Option Nat := do
  let (dir,answer) ← (attempts s need).getLast?
  let _ ← answer
  return dir

def misses (ds : List Nat) : List Attempt := ds.map fun dir => (dir,none)

/-- This specification uses only directory order, entry and object
lookups. A hit leaves the suffix unconstrained. -/
inductive Recorded (s : Search) (need : Bytes) : List Attempt → Prop
  | absent (missing : Miss s need s.order) : Recorded s need (misses s.order)
  | found {pre post : List Nat} {dir : Nat} {f : File}
      (order : s.order = pre ++ dir :: post) (early : Miss s need pre)
      (hit : Hit s need dir f) : Recorded s need (misses pre ++ [(dir,some f)])

variable {s t : Search} {need : Bytes} {d : Nat} {f : File} {c : Option File}
  {pre post tail : List Nat} {rows : List Attempt}

private theorem skip (miss : Miss s need pre) (ds : List Nat) :
    scan (probe s need) (pre ++ ds) = misses pre ++ scan (probe s need) ds := by
  induction pre with
  | nil => rfl
  | cons a rest ih =>
    have absent : probe s need a = none := by
      cases eq : probe s need a with
      | none => rfl
      | some g => exact (miss a (List.mem_cons_self _ _) g (probe_iff.mp eq)).elim
    have next := ih (fun _ h => miss _ (List.mem_cons_of_mem _ h))
    rw [List.cons_append,scan,absent,next]
    rfl

theorem all_miss (miss : Miss s need s.order) :
    attempts s need = misses s.order := by
  simpa [attempts,scan] using skip miss []

theorem found (order : s.order = pre ++ d :: post) (miss : Miss s need pre)
    (hit : Hit s need d f) : attempts s need = misses pre ++ [(d,some f)] := by
  rw [attempts,order,skip miss,scan,probe_iff.mpr hit]

theorem recorded (s : Search) (need : Bytes) : Recorded s need (attempts s need) := by
  cases eq : select s need with
  | none =>
    have miss : Miss s need s.order := select_iff.mp eq
    rw [all_miss miss]
    exact .absent miss
  | some f =>
    obtain ⟨pre,d,post,order,miss,hit⟩ := select_iff.mp eq
    rw [found order miss hit]
    exact .found order miss hit

theorem attempts_iff : attempts s need = rows ↔ Recorded s need rows := by
  constructor
  · rintro rfl; exact recorded _ _
  · intro trace
    cases trace with
    | absent miss => exact all_miss miss
    | found order miss hit => exact found order miss hit

theorem chosen_iff : Chosen s need c ↔ (attempts s need).getLast?.bind Prod.snd = c := by
  rw [← select_iff]
  cases eq : select s need with
  | none =>
    rw [all_miss (s := s) (need := need) (select_iff.mp eq),misses,List.getLast?_map]
    cases s.order.getLast? <;> rfl
  | some f =>
    obtain ⟨pre,d,post,order,miss,hit⟩ := select_iff.mp eq
    rw [found order miss hit,List.getLast?_concat]
    rfl

theorem selected (s : Search) (need : Bytes) :
    (attempts s need).getLast?.bind Prod.snd = select s need :=
  chosen_iff.mp (select_iff.mp rfl)

theorem winner_none : winner s need = none ↔ Chosen s need none := by
  rw [chosen_iff,winner]
  cases (attempts s need).getLast? with
  | none => simp
  | some pair =>
    obtain ⟨dir,_|file⟩ := pair <;> simp

theorem last_iff : (attempts s need).getLast? = some (d,some f) ↔
    winner s need = some d ∧ Chosen s need (some f) := by
  rw [chosen_iff,winner]
  cases (attempts s need).getLast? with
  | none => simp
  | some pair =>
    obtain ⟨dir,_|file⟩ := pair <;> simp

theorem winner_some : winner s need = some d ↔
    ∃ pre post f, s.order = pre ++ d :: post ∧ Miss s need pre ∧ Hit s need d f := by
  constructor
  · intro won
    cases eq : select s need with
    | none => cases (winner_none.mpr (select_iff.mp eq)).symm.trans won
    | some f =>
      obtain ⟨pre,a,post,order,miss,hit⟩ := select_iff.mp eq
      have last := last_iff.mpr ⟨won,select_iff.mp eq⟩
      rw [found order miss hit,List.getLast?_concat] at last
      cases last
      exact ⟨_,_,_,order,miss,hit⟩
  · rintro ⟨pre,post,f,order,miss,hit⟩
    exact ((last_iff (f := f)).mp (by rw [found order miss hit,List.getLast?_concat])).1

theorem misses_dirs (ds : List Nat) : (misses ds).map Prod.fst = ds := by
  simp [misses,Function.comp_def]

theorem tried_prefix (s : Search) (need : Bytes) :
    (attempts s need).map Prod.fst <+: s.order := by
  generalize eq : attempts s need = rows
  cases attempts_iff.mp eq with
  | absent miss => rw [misses_dirs]; exact List.prefix_rfl
  | @found pre post d f order miss hit =>
    refine ⟨post,?_⟩
    simp [misses_dirs,order]

theorem length_le (s : Search) (need : Bytes) : (attempts s need).length ≤ s.order.length := by
  simpa using (tried_prefix s need).length_le

/-- A hit occurs exactly once as an outcome. Earlier miss directories
can repeat arbitrarily, but none can be the winning directory. -/
theorem hit_iff : (d,some f) ∈ attempts s need ↔ winner s need = some d ∧
    Chosen s need (some f) := by
  rw [← last_iff]
  generalize eq : attempts s need = rows
  cases attempts_iff.mp eq with
  | absent miss =>
    rw [misses,List.getLast?_map]
    cases s.order.getLast? <;> simp
  | found order miss hit =>
    rw [List.getLast?_concat]
    simp [misses,eq_comm]

theorem not_earlier (miss : Miss s need pre) (hit : Hit s need d f) : d ∉ pre :=
  fun mem => miss d mem f hit

theorem outcome (mem : (d,c) ∈ attempts s need) : probe s need d = c := by
  generalize eq : attempts s need = rows at mem
  have skipped {dirs} (miss : Miss s need dirs) (row : (d,c) ∈ misses dirs) :
      probe s need d = c := by
    obtain ⟨dir,seen,e⟩ := List.mem_map.mp row
    cases e
    cases result : probe s need d with
    | none => rfl
    | some g => exact (miss d seen g (probe_iff.mp result)).elim
  cases attempts_iff.mp eq with
  | absent miss => exact skipped miss mem
  | found order miss hit =>
    rcases List.mem_append.mp mem with prior|last
    · exact skipped miss prior
    · cases List.mem_singleton.mp last
      exact probe_iff.mpr hit

theorem shadow (miss : Miss s need pre) (hit : Hit s need d f) (tail : List Nat) :
    let t := {s with order := pre ++ d :: tail}
    attempts t need = misses pre ++ [(d,some f)] ∧ winner t need = some d := by
  exact ⟨found (post := tail) rfl miss hit,winner_some.mpr ⟨pre,tail,f,rfl,miss,hit⟩⟩

theorem replace_suffix (order : s.order = pre ++ d :: post) (order' : t.order = pre ++ d :: tail)
    (miss : Miss s need pre) (hit : Hit s need d f)
    (agree : ∀ a ∈ pre ++ [d], probe s need a = probe t need a) :
    attempts s need = attempts t need ∧ winner s need = winner t need := by
  have early : Miss t need pre := by
    intro a ha g win
    exact miss a ha g (probe_iff.mp
      ((agree a (List.mem_append_left _ ha)).trans (probe_iff.mpr win)))
  have win : Hit t need d f := by
    rw [← probe_iff,← agree d (by simp)]
    exact probe_iff.mpr hit
  have trace := (found order miss hit).trans (found order' early win).symm
  exact ⟨trace,by rw [winner,winner,trace]⟩

/-- A successful trace permits a different suffix. An all-miss trace
must exhaust the new order as well, even if the added entries miss. -/
def Follows (s t : Search) (need : Bytes) : Prop :=
  (attempts s need).map Prod.fst <+: t.order ∧
    (winner s need = none → (attempts s need).map Prod.fst = t.order)

theorem replay_iff : attempts s need = attempts t need ↔
    Follows s t need ∧
      ∀ a ∈ (attempts s need).map Prod.fst, probe s need a = probe t need a := by
  constructor
  · intro eq
    refine ⟨⟨eq.symm ▸ tried_prefix t need,?_⟩,?_⟩
    · intro none
      rw [winner,eq] at none
      have miss : Miss t need t.order := winner_none.mp none
      rw [eq,all_miss miss,misses_dirs]
    · intro a member
      obtain ⟨⟨d,v⟩,row,rfl⟩ := List.mem_map.mp member
      exact (outcome row).trans (outcome (s := t) (eq ▸ row)).symm
  · rintro ⟨⟨pref,empty⟩,agree⟩
    cases result : select s need with
    | none =>
      have miss : Miss s need s.order := select_iff.mp result
      have ord := empty (winner_none.mpr miss)
      rw [all_miss miss,misses_dirs] at ord agree
      have other : Miss t need t.order := by
        rw [← ord]
        intro a ha g hit
        exact miss a ha g (probe_iff.mp ((agree a ha).trans (probe_iff.mpr hit)))
      rw [all_miss miss,all_miss other,ord]
    | some f =>
      obtain ⟨pre,d,post,order,miss,hit⟩ := select_iff.mp result
      rw [found order miss hit,List.map_append,misses_dirs,List.map_singleton] at pref agree
      obtain ⟨tail,eq⟩ := pref
      have order' : t.order = pre ++ d :: tail := by simpa using eq.symm
      exact (replace_suffix order order' miss hit agree).1

/-- A finite list of the consulted directory keys, retaining repeats. -/
def support (s : Search) (needs : List Bytes) : List (Bytes × Nat) :=
  needs.flatMap fun key => (attempts s key).map fun row => (key,row.1)

theorem support_iff {needs : List Bytes} : (need,d) ∈ support s needs ↔
    need ∈ needs ∧ d ∈ (attempts s need).map Prod.fst := by
  simp only [support,List.mem_flatMap,List.mem_map,Prod.mk.injEq]
  constructor
  · rintro ⟨key,h,r,m,rfl,rfl⟩
    exact ⟨h,r,m,rfl⟩
  · rintro ⟨h,r,m,rfl⟩
    exact ⟨_,h,r,m,rfl,rfl⟩

theorem support_bound (s : Search) (needs : List Bytes) :
    (support s needs).length ≤ needs.length * s.order.length := by
  induction needs with
  | nil => simp [support]
  | cons key needs ih =>
    unfold support at *
    rw [List.flatMap_cons,List.length_append,List.length_map,List.length_cons,Nat.succ_mul,
      Nat.add_comm]
    exact Nat.add_le_add ih (length_le s key)

theorem family_iff {needs : List Bytes} :
    (∀ key ∈ needs, attempts s key = attempts t key) ↔
      (∀ key ∈ needs, Follows s t key) ∧
      ∀ key dir, (key,dir) ∈ support s needs → probe s key dir = probe t key dir := by
  constructor
  · intro same
    refine ⟨fun key h => (replay_iff.mp (same key h)).1,?_⟩
    intro key dir read
    obtain ⟨member,visit⟩ := support_iff.mp read
    exact (replay_iff.mp (same key member)).2 dir visit
  · rintro ⟨orders,values⟩ key h
    exact replay_iff.mpr ⟨orders key h,fun dir visit =>
      values key dir (support_iff.mpr ⟨h,visit⟩)⟩

/-- Two missed probes of the same dangling entry remain visible. A
present object with zero bytes stops the search, hiding the suffix. -/
theorem repeated :
    let key : Bytes := [7]
    let s : Search := ⟨[3,3,5,9],[((3,key),2),((5,key),4)],[(4,#[])]⟩
    attempts s key = [(3,none),(3,none),(5,some (key,#[]))] ∧
    winner s key = some 5 := by decide +kernel

/-- Equal selected file bytes alone need not identify the winning path. -/
theorem aliases :
    let key : Bytes := [7]
    let s : Search := ⟨[3,5],[((3,key),4),((5,key),4)],[(4,#[1])]⟩
    select s key = select (OwnerPath.rev s) key ∧ winner s key = some 3 ∧
      winner (OwnerPath.rev s) key = some 5 := by decide +kernel

end AbiLean.DiscoverSearch
