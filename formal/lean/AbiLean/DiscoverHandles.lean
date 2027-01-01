/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverWindows

/-!
# Immutable file descriptions and private mappings

Publishing replaces a directory entry with a new immutable image. Open
descriptors and mappings hold the image they acquired. Descriptor numbers
may be reused after close. Mapping identifiers are fresh and remain live.
In-place mutation, unmapping, mapping replacement, and concurrent syscalls
are outside this model. Private relocation stores are applied separately
to the bytes obtained from a mapping.
-/
namespace AbiLean.DiscoverHandles
open GnuImage (Raw)

abbrev Table := Nat → Option Raw

structure State where
  paths : Table
  handles : Table
  maps : Table

def empty : State := ⟨fun _ => none,fun _ => none,fun _ => none⟩

inductive Action where
  | publish (path : Nat) (raw : Raw)
  | acquire (path fd : Nat)
  | map (fd id : Nat)
  | close (fd : Nat)

def put (table : Table) (key : Nat) (value : Option Raw) : Table :=
  fun j => if j = key then value else table j

def step (s : State) : Action → Option State
  | .publish path raw => some {s with paths := put s.paths path (some raw)}
  | .acquire path fd => do
    let raw ← s.paths path
    if (s.handles fd).isNone then some {s with handles := put s.handles fd (some raw)}
    else none
  | .map fd id => do
    let raw ← s.handles fd
    if (s.maps id).isNone then some {s with maps := put s.maps id (some raw)}
    else none
  | .close fd =>
    if (s.handles fd).isSome then some {s with handles := put s.handles fd none}
    else none

def run (s : State) : List Action → Option State
  | [] => some s
  | a :: rest => (step s a).bind fun t => run t rest

variable {s t u : State} {a : Action} {actions : List Action} {fd path id : Nat} {raw : Raw}

theorem acquired (lookup : s.paths path = some raw) (ok : step s (.acquire path fd) = some t) :
    t.handles fd = some raw := by
  simp only [step,lookup,bind,Option.some_bind] at ok
  split at ok
  · cases ok; simp [put]
  · contradiction

theorem mapped (live : s.handles fd = some raw) (ok : step s (.map fd id) = some t) :
    t.maps id = some raw := by
  simp only [step,live,bind,Option.some_bind] at ok
  split at ok
  · cases ok; simp [put]
  · contradiction

private theorem keeps (live : s.handles fd = some raw) (other : a ≠ .close fd)
    (ok : step s a = some t) : t.handles fd = some raw := by
  cases a with
  | publish => cases ok; exact live
  | acquire path j =>
    obtain ⟨_,_,next⟩ := Option.bind_eq_some.mp ok
    split at next
    · rename_i free
      have ne : fd ≠ j := by rintro rfl; simp [live] at free
      cases next
      simp only [put,if_neg ne,live]
    · contradiction
  | map =>
    obtain ⟨_,_,next⟩ := Option.bind_eq_some.mp ok
    split at next
    · cases next; exact live
    · contradiction
  | close j =>
    have ne : fd ≠ j := fun eq => other (by rw [eq])
    rw [step] at ok
    split at ok
    · cases ok; simp only [put,if_neg ne,live]
    · contradiction

private theorem retains (live : s.maps id = some raw)
    (ok : step s a = some t) : t.maps id = some raw := by
  cases a with
  | publish => cases ok; exact live
  | acquire =>
    obtain ⟨_,_,next⟩ := Option.bind_eq_some.mp ok
    split at next
    · cases next; exact live
    · contradiction
  | map fd j =>
    obtain ⟨_,_,next⟩ := Option.bind_eq_some.mp ok
    split at next
    · rename_i free
      have ne : id ≠ j := by rintro rfl; simp [live] at free
      cases next
      simp only [put,if_neg ne,live]
    · contradiction
  | close =>
    rw [step] at ok
    split at ok
    · cases ok; exact live
    · contradiction

theorem handle_stable (live : s.handles fd = some raw) (openFd : .close fd ∉ actions)
    (ok : run s actions = some t) : t.handles fd = some raw := by
  induction actions generalizing s with
  | nil => cases ok; exact live
  | cons a rest ih =>
    obtain ⟨v,one,tail⟩ := Option.bind_eq_some.mp ok
    rw [List.mem_cons,not_or] at openFd
    exact ih (keeps live (Ne.symm openFd.1) one) openFd.2 tail

theorem map_stable (live : s.maps id = some raw) (ok : run s actions = some t) :
    t.maps id = some raw := by
  induction actions generalizing s with
  | nil => cases ok; exact live
  | cons a rest ih =>
    obtain ⟨v,one,tail⟩ := Option.bind_eq_some.mp ok
    exact ih (retains live one) tail

/-- Neither the number of publications nor the target path of each
publication matters between a successful open and a map of its handle. -/
theorem opened_image {first last : State} {after : List Action}
    (lookup : s.paths path = some raw)
    (opened : step s (.acquire path fd) = some first)
    (openFd : .close fd ∉ actions) (between : run first actions = some t)
    (mapping : step t (.map fd id) = some u) (later : run u after = some last) :
    t.handles fd = some raw ∧ last.maps id = some raw := by
  have live := handle_stable (acquired lookup opened) openFd between
  exact ⟨live,map_stable (mapped live mapping) later⟩

theorem rename (old new : Raw) (path fd a b : Nat) (distinct : a ≠ b) :
    ∃ s t u,
      run empty [.publish path old,.acquire path fd,.publish path new,.map fd a] = some s ∧
      s.handles fd = some old ∧ s.maps a = some old ∧ s.paths path = some new ∧
      run s [.close fd,.acquire path fd,.map fd b] = some t ∧
      t.handles fd = some new ∧ t.maps a = some old ∧ t.maps b = some new ∧
      run t [.close fd] = some u ∧ u.handles fd = none ∧
      u.maps a = some old ∧ u.maps b = some new := by
  let paths := put (put empty.paths path (some old)) path (some new)
  let s : State := ⟨paths,put empty.handles fd (some old),put empty.maps a (some old)⟩
  let t : State := ⟨paths,put (put s.handles fd none) fd (some new),put s.maps b (some new)⟩
  let u : State := {t with handles := put t.handles fd none}
  refine ⟨s,t,u,?_⟩
  simp [s,t,u,paths,empty,put,run,step,distinct,Ne.symm distinct]

open DiscoverFootprint (Agree footprint)
open DiscoverWindows (Verified Covered Preserves)
open LiveSpace (Site hi base)
open PhaseData (Inputs image)
open OwnerPlacement (Bases)
open DataPlan (Patch)
open LiveSlices (Window)

/-- Replay uses the backing image acquired by the mapping, independent
of the current pathname and descriptor tables. -/
def Replays (s : State) (id : Nat) (x : Inputs) (b : Bases) (r : Site)
    (ps : List Patch) (ws : List Window) :=
  ∃ payload, s.maps id = some payload ∧ Preserves x b r ps ws payload

theorem replay_iff {x : Inputs} {b : Bases} {r : Site} {ws : List Window}
    (v : Verified x b r) (inside : Covered x b r ws) (live : s.maps id = some raw)
    (ok : run s actions = some t) (ps : List Patch) :
    Replays t id x b r ps ws ↔
      Agree (image x r).raw raw (footprint (hi r) (base b r) ps ws) := by
  rw [← v.fetch_iff inside]
  have same := map_stable live ok
  constructor
  · rintro ⟨payload,hit,reads⟩
    cases Option.some.inj (same.symm.trans hit)
    exact reads
  · exact fun reads => ⟨raw,same,reads⟩

end AbiLean.DiscoverHandles
