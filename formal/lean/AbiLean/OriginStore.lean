/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.GnuImage

/-!
# File objects behind two private mappings

The inventory identifies already authenticated, sealed objects by key.
A path names a key, a successful open records that key in a descriptor,
and each mapping records the key obtained from the descriptor. Reading
the backing image consults the current object contents. An update to an
unsealed key can therefore affect both existing and future mappings.

Paths can be rebound to arbitrary keys, even unavailable ones. An open
requires actual bytes. A descriptor can be reused after close. Mapping
identifiers remain live. This models backing images before any private
writes and assumes neither a particular seal mechanism nor an atomic
multi-call operation.
-/
namespace AbiLean.OriginStore
open GnuImage (Raw)

abbrev Inventory := Nat → Option Raw

structure State where
  paths : String → Option Nat
  fds : Nat → Option Nat
  maps : Nat → Option Nat
  changes : Inventory

def empty : State := ⟨fun _ => none,fun _ => none,fun _ => none,fun _ => none⟩

private def put {α β : Type} [DecidableEq α] (f : α → β) (key : α) (v : β) :=
  fun i => if i = key then v else f i

/-- An update takes precedence over the initial inventory. Stability
therefore needs a proof that the updates cannot affect sealed keys. -/
def contents (inv : Inventory) (s : State) (key : Nat) :=
  (s.changes key).or (inv key)

def backing (inv : Inventory) (s : State) (id : Nat) : Option Raw :=
  (s.maps id).bind (contents inv s)

inductive Action where
  | publish (path : String) (key : Nat)
  | acquire (path : String) (fd : Nat)
  | map (fd id : Nat)
  | close (fd : Nat)
  | mutate (key : Nat) (raw : Raw)

def step (inv : Inventory) (s : State) : Action → Option State
  | .publish path key => some {s with paths := put s.paths path (some key)}
  | .acquire path fd =>
    if (s.fds fd).isNone && (s.paths path).any (fun k => (contents inv s k).isSome)
    then some {s with fds := put s.fds fd (s.paths path)} else none
  | .map fd id =>
    if (s.fds fd).isSome && (s.maps id).isNone
    then some {s with maps := put s.maps id (s.fds fd)} else none
  | .close fd =>
    if (s.fds fd).isSome then some {s with fds := put s.fds fd none} else none
  | .mutate key raw =>
    if (inv key).isNone then some {s with changes := put s.changes key (some raw)} else none

def run (inv : Inventory) (s : State) : List Action → Option State
  | [] => some s
  | a :: more => (step inv s a).bind fun t => run inv t more

variable {inv : Inventory} {s t u : State} {a : Action} {xs ys : List Action}
  {fd id key : Nat} {path : String} {raw : Raw}

theorem append (inv : Inventory) (s : State) (xs ys : List Action) :
    run inv s (xs ++ ys) = (run inv s xs).bind (fun t => run inv t ys) := by
  induction xs generalizing s with
  | nil => rfl
  | cons a xs ih =>
    rw [List.cons_append,run,run,Option.bind_assoc]
    cases step inv s a
    · rfl
    · exact ih _

theorem denied (sealed : inv key = some raw) (s : State) (new : Raw) :
    step inv s (.mutate key new) = none := by simp [step,sealed]

theorem mutable (free : inv key = none) (s : State) (new : Raw) :
    ∃ t, step inv s (.mutate key new) = some t ∧ contents inv t key = some new ∧
      ∀ id, s.maps id = some key → backing inv t id = some new := by
  refine ⟨{s with changes := put s.changes key (some new)},by simp [step,free],?_,?_⟩
  · simp [contents,put]
  · intro id hit
    simp [backing,hit,contents,put]

private theorem intact (ok : step inv s a = some t) (sealed : inv key = some raw) :
    t.changes key = s.changes key := by
  cases a with
  | publish => cases ok; rfl
  | mutate k new =>
    rw [step] at ok
    split at ok
    · rename_i free
      have ne : key ≠ k := by rintro rfl; simp [sealed] at free
      cases ok
      simp [put,ne]
    · contradiction
  | _ => rw [step] at ok; split at ok <;> cases ok <;> rfl

theorem stable (ok : run inv s xs = some t) (sealed : inv key = some raw) :
    contents inv t key = contents inv s key := by
  induction xs generalizing s with
  | nil => cases ok; rfl
  | cons a xs ih =>
    obtain ⟨_,one,tail⟩ := Option.bind_eq_some.mp ok
    rw [ih tail,contents,contents,intact one sealed]

theorem original (ok : run inv empty xs = some t) (sealed : inv key = some raw) :
    contents inv t key = some raw :=
  (stable ok sealed).trans sealed

private theorem holds (ok : step inv s a = some t) (live : s.fds fd = some key)
    (other : a ≠ .close fd) : t.fds fd = some key := by
  cases a with
  | publish => cases ok; exact live
  | acquire path j =>
    rw [step] at ok
    split at ok
    · rename_i free
      have ne : fd ≠ j := by rintro rfl; simp [live] at free
      cases ok
      simp [put,ne,live]
    · contradiction
  | close j =>
    have ne : fd ≠ j := fun eq => other (by rw [eq])
    rw [step] at ok
    split at ok
    · cases ok; simp [put,ne,live]
    · contradiction
  | _ => rw [step] at ok; split at ok <;> cases ok <;> exact live

theorem descriptor (ok : run inv s xs = some t) (live : s.fds fd = some key)
    (openFd : .close fd ∉ xs) : t.fds fd = some key := by
  induction xs generalizing s with
  | nil => cases ok; exact live
  | cons a xs ih =>
    obtain ⟨_,one,tail⟩ := Option.bind_eq_some.mp ok
    rw [List.mem_cons,not_or] at openFd
    exact ih tail (holds one live (Ne.symm openFd.1)) openFd.2

private theorem preserves (ok : step inv s a = some t) (live : s.maps id = some key) :
    t.maps id = some key := by
  cases a with
  | publish => cases ok; exact live
  | map fd j =>
    rw [step] at ok
    split at ok
    · rename_i free
      have ne : id ≠ j := by rintro rfl; simp [live] at free
      cases ok
      simp [put,ne,live]
    · contradiction
  | _ => rw [step] at ok; split at ok <;> cases ok <;> exact live

theorem mapping (ok : run inv s xs = some t) (live : s.maps id = some key) :
    t.maps id = some key := by
  induction xs generalizing s with
  | nil => cases ok; exact live
  | cons a xs ih =>
    obtain ⟨_,one,tail⟩ := Option.bind_eq_some.mp ok
    exact ih tail (preserves one live)

theorem then_run (first : run inv s xs = some t) (last : run inv t ys = some u) :
    run inv s (xs ++ ys) = some u := by rw [append,first]; exact last

theorem once (ok : step inv s a = some t) : run inv s [a] = some t := by rw [run,ok]; rfl

theorem acquired (name : s.paths path = some key)
    (ok : step inv s (.acquire path fd) = some t) : t.fds fd = some key := by
  rw [step] at ok
  split at ok
  · cases ok; simp [put,name]
  · contradiction

theorem mapped (live : s.fds fd = some key)
    (ok : step inv s (.map fd id) = some t) : t.maps id = some key := by
  rw [step] at ok
  split at ok
  · cases ok; simp [put,live]
  · contradiction

/-- A later close and reuse can occur anywhere in the suffix. Earlier
actions can republish names and update unsealed objects. -/
theorem both {history more : List Action} {opened first mid second : State} {i j : Nat}
    (init : run inv empty history = some s) (name : s.paths path = some key)
    (sealed : inv key = some raw)
    (openNow : step inv s (.acquire path fd) = some opened)
    (before : run inv opened xs = some t) (held : .close fd ∉ xs)
    (one : step inv t (.map fd i) = some first)
    (between : run inv first ys = some mid) (still : .close fd ∉ ys)
    (two : step inv mid (.map fd j) = some second)
    (later : run inv second more = some u) :
    u.maps i = some key ∧ u.maps j = some key ∧
      backing inv u i = some raw ∧ backing inv u j = some raw := by
  have fd1 := descriptor before (acquired name openNow) held
  have fd2 := descriptor between (holds one fd1 (by simp)) still
  have tail := then_run between (then_run (once two) later)
  have endRun := then_run init (then_run (once openNow)
    (then_run before (then_run (once one) tail)))
  have left := mapping tail (mapped fd1 one)
  have right := mapping later (mapped fd2 two)
  have value := original endRun sealed
  simp only [left,right,backing,Option.some_bind,value,and_self]

structure Block where
  key : Nat
  path : String
  first : Nat
  second : Nat
  deriving Repr, DecidableEq

abbrev Updates := Block → List (String × Nat)

def ids (bs : List Block) := bs.flatMap fun q => [q.first,q.second]

def publish (ps : List (String × Nat)) : List Action :=
  ps.map fun p => .publish p.1 p.2

def calls (q : Block) (before between : Updates) : List Action :=
  [.publish q.path q.key,.acquire q.path 3] ++ publish (before q) ++
    [.map 3 q.first] ++ publish (between q) ++ [.map 3 q.second,.close 3]

def script (bs : List Block) (before between : Updates) : List Action :=
  bs.flatMap fun q => calls q before between

private theorem publication (inv : Inventory) (s : State) (updates : List (String × Nat)) :
    ∃ t, run inv s (publish updates) = some t ∧
      t.fds = s.fds ∧ t.maps = s.maps ∧ t.changes = s.changes := by
  induction updates generalizing s with
  | nil => exact ⟨s,rfl,rfl,rfl,rfl⟩
  | cons p ps ih =>
    exact ih {s with paths := put s.paths p.1 (some p.2)}

private theorem one_block (q : Block) (before between : Updates)
    (available : contents inv s q.key = some raw)
    (free : s.fds 3 = none) (a : s.maps q.first = none) (b : s.maps q.second = none)
    (ne : q.first ≠ q.second) :
    ∃ t, run inv s (calls q before between) = some t ∧ t.fds 3 = none ∧
      t.maps q.first = some q.key ∧ t.maps q.second = some q.key ∧
      ∀ j, j ≠ q.first → j ≠ q.second → t.maps j = s.maps j := by
  let opened := {s with paths := put s.paths q.path (some q.key), fds := put s.fds 3 (some q.key)}
  have start : run inv s [.publish q.path q.key,.acquire q.path 3] = some opened := by
    unfold contents at available
    simp [opened,put,run,step,contents,free]
    intro l r
    rw [l,r] at available
    contradiction
  obtain ⟨t,early,ft,mt,_⟩ := publication inv opened (before q)
  have live : t.fds 3 = some q.key := by simp [ft,opened,put]
  have mapEq : t.maps = s.maps := mt
  let first := {t with maps := put t.maps q.first (some q.key)}
  have one : run inv t [.map 3 q.first] = some first := by
    simp [run,step,live,mapEq,a,first]
  obtain ⟨u,mid,fu,mu,_⟩ := publication inv first (between q)
  have live' : u.fds 3 = some q.key := by rw [fu]; exact live
  have free' : u.maps q.second = none := by simp [mu,first,mapEq,put,Ne.symm ne,b]
  let last := {u with fds := put u.fds 3 none, maps := put u.maps q.second (some q.key)}
  have stop : run inv u [.map 3 q.second,.close 3] = some last := by
    simp [run,step,live',free',last]
  refine ⟨last,then_run (then_run (then_run (then_run start early) one) mid) stop,?_⟩
  simp [last,mu,first,mapEq,put,ne]
  intro j hj hk
  simp [hj,hk]

private theorem build {history : List Action} (init : run inv empty history = some s)
    (bs : List Block) (before between : Updates)
    (available : ∀ q ∈ bs, ∃ raw, inv q.key = some raw)
    (fresh : (ids bs).Nodup) (idle : s.fds 3 = none)
    (unused : ∀ j ∈ ids bs, s.maps j = none) :
    ∃ t, run inv s (script bs before between) = some t ∧ t.fds 3 = none ∧
      ∀ q ∈ bs, t.maps q.first = some q.key ∧ t.maps q.second = some q.key := by
  induction bs generalizing s history with
  | nil => exact ⟨s,rfl,idle,by simp⟩
  | cons q bs ih =>
    have parts : ids (q :: bs) = q.first :: q.second :: ids bs := rfl
    rw [parts] at fresh unused
    obtain ⟨ha,hb,rest⟩ := (by simpa only [List.nodup_cons] using fresh :
      q.first ∉ q.second :: ids bs ∧ q.second ∉ ids bs ∧ (ids bs).Nodup)
    obtain ⟨raw,ok⟩ := available q (by simp)
    obtain ⟨t,exec,free,one,two,unchanged⟩ := one_block q before between
      (original init ok) idle (unused _ (by simp)) (unused _ (by simp))
      (fun eq => ha (by simp [eq]))
    have other (j) (hit : j ∈ ids bs) : t.maps j = none := by
      rw [unchanged j (fun eq => ha (List.mem_cons_of_mem _ (eq ▸ hit)))
        (fun eq => hb (eq ▸ hit))]
      exact unused _ (by simp [hit])
    obtain ⟨u,go,last,all⟩ := ih (then_run init exec)
      (fun _ hit => available _ (List.mem_cons_of_mem _ hit)) rest free other
    refine ⟨u,then_run exec go,last,?_⟩
    intro p hit
    rcases List.mem_cons.mp hit with rfl | mem
    · exact ⟨mapping go one,mapping go two⟩
    · exact all _ mem

/-- All blocks share descriptor number 3. Later actions are unrestricted,
including any number of subsequent closes and reopens of that number. -/
theorem realize (inv : Inventory) (bs : List Block)
    (available : ∀ q ∈ bs, ∃ raw, inv q.key = some raw)
    (fresh : (ids bs).Nodup) (before between : Updates) :
    ∃ s, run inv empty (script bs before between) = some s ∧ s.fds 3 = none ∧
      ∀ suffix t, run inv s suffix = some t → ∀ q ∈ bs,
        t.maps q.first = some q.key ∧ t.maps q.second = some q.key ∧
        backing inv t q.first = inv q.key ∧ backing inv t q.second = inv q.key := by
  obtain ⟨s,ok,free,all⟩ := build (inv := inv) (history := []) (s := empty) rfl
    bs before between available fresh rfl (fun _ _ => rfl)
  refine ⟨s,ok,free,?_⟩
  intro suffix t endRun q mem
  obtain ⟨a,b⟩ := all q mem
  obtain ⟨raw,sealed⟩ := available q mem
  have left := mapping endRun a
  have right := mapping endRun b
  have bytes := original (then_run ok endRun) sealed
  simp only [backing,left,right,Option.some_bind,bytes,sealed,and_self]

theorem realize_ok {bs : List Block} {before between : Updates}
    (available : ∀ q ∈ bs, ∃ raw, inv q.key = some raw)
    (fresh : (ids bs).Nodup)
    (ok : run inv empty (script bs before between) = some s) :
    s.fds 3 = none ∧ ∀ suffix t, run inv s suffix = some t → ∀ q ∈ bs,
      t.maps q.first = some q.key ∧ t.maps q.second = some q.key ∧
      backing inv t q.first = inv q.key ∧ backing inv t q.second = inv q.key := by
  obtain ⟨t,exec,all⟩ := realize inv bs available fresh before between
  cases Option.some.inj (ok.symm.trans exec)
  exact all

private def enumerate : List (Nat × String) → Nat → List Block
  | [],_ => []
  | p :: rest,start =>
    ⟨p.1,p.2,2*start,2*start+1⟩ :: enumerate rest (start+1)

def blocks (xs : List (Nat × String)) (start : Nat := 0) := enumerate xs start

private theorem consecutive (xs : List (Nat × String)) (start : Nat) :
    ids (enumerate xs start) = List.range' (2*start) (2*xs.length) := by
  induction xs generalizing start with
  | nil => rfl
  | cons p xs ih =>
    change 2*start :: (2*start+1) :: ids (enumerate xs (start+1)) = _
    rw [List.length_cons,Nat.mul_add,Nat.mul_one,List.range'_succ,List.range'_succ,
      ih,Nat.mul_add,Nat.mul_one]

theorem distinct (xs : List (Nat × String)) (start : Nat := 0) :
    (ids (blocks xs start)).Nodup := by
  rw [blocks,consecutive]
  exact List.nodup_range' _ _

private theorem has {xs : List (Nat × String)} {q : Block}
    (start : Nat) (mem : q ∈ enumerate xs start) : (q.key,q.path) ∈ xs := by
  induction xs generalizing start with
  | nil => contradiction
  | cons p xs ih =>
    rcases List.mem_cons.mp mem with rfl | hit
    · exact List.mem_cons_self _ _
    · exact List.mem_cons_of_mem _ (ih _ hit)

private theorem numbered_at {xs : List (Nat × String)} {i : Nat}
    (start : Nat) (hit : xs[i]? = some (key,path)) :
    Block.mk key path (2*(start+i)) (2*(start+i)+1) ∈ enumerate xs start := by
  induction xs generalizing start i with
  | nil => simp at hit
  | cons p xs ih =>
    cases i with
    | zero =>
      rw [List.getElem?_cons_zero] at hit
      cases Option.some.inj hit
      exact List.mem_cons_self _ _
    | succ i =>
      rw [List.getElem?_cons_succ] at hit
      rw [show start+(i+1) = (start+1)+i by omega]
      exact List.mem_cons_of_mem _ (ih _ hit)

/-- Repeated paths and repeated keys are allowed. Identifiers track
individual occurrences, so a caller can retrieve an exact pair of maps
from an index in the original list. -/
theorem numbered (inv : Inventory) (xs : List (Nat × String))
    (available : ∀ p ∈ xs, ∃ raw, inv p.1 = some raw) (before between : Updates) :
    ∃ s, run inv empty (script (blocks xs) before between) = some s ∧ s.fds 3 = none ∧
      ∀ suffix t, run inv s suffix = some t → ∀ i key path, xs[i]? = some (key,path) →
        t.maps (2*i) = some key ∧ t.maps (2*i+1) = some key ∧
        backing inv t (2*i) = inv key ∧ backing inv t (2*i+1) = inv key := by
  obtain ⟨s,ok,free,all⟩ := realize inv (blocks xs)
    (fun _ mem => available _ (has 0 mem)) (distinct xs) before between
  refine ⟨s,ok,free,?_⟩
  intro suffix t done i key path hit
  have mem := numbered_at 0 hit
  rw [Nat.zero_add] at mem
  exact all suffix t done _ mem

theorem numbered_ok {xs : List (Nat × String)} {before between : Updates}
    (available : ∀ p ∈ xs, ∃ raw, inv p.1 = some raw)
    (ok : run inv empty (script (blocks xs) before between) = some s) :
    s.fds 3 = none ∧ ∀ suffix t, run inv s suffix = some t →
      ∀ i key path, xs[i]? = some (key,path) →
        t.maps (2*i) = some key ∧ t.maps (2*i+1) = some key ∧
        backing inv t (2*i) = inv key ∧ backing inv t (2*i+1) = inv key := by
  obtain ⟨t,exec,all⟩ := numbered inv xs available before between
  cases Option.some.inj (ok.symm.trans exec)
  exact all

end AbiLean.OriginStore
