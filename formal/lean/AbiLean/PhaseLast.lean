/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveConflict
import AbiLean.PageOrder

/-!
# Exact byte stability at prescribed reads

A query records the writes that have occurred before a read. The checker
visits only addresses touched by those writes. At each such address the
last covering write determines the byte. We report the first failing
query, its least changed offset and the precise occurrence of that write.
Indices start at zero, even for repeated identical patches.

There are no separation assumptions. Initial availability is needed
only for the equivalence with whole-window fetches.
-/
namespace AbiLean.PhaseLast
open LiveSlices (Window)
open LiveMap (fetch fetch_iff fetch_congr)
open DataMemory (Memory)
open DataPlan (Patch Covers applyAll)
open PageOrder (byte)

structure Query where
  prior : List Patch
  window : Window
  deriving Repr, DecidableEq

def Mapped (mem : Memory) (qs : List Query) :=
  ∀ q ∈ qs, ∃ bs, fetch mem q.window.start q.window.size = some bs

def Same (mem : Memory) (q : Query) :=
  ∀ j < q.window.size, applyAll mem q.prior (q.window.start+j) = mem (q.window.start+j)

def Latest (ps : List Patch) (x i : Nat) (p : Patch) :=
  ∃ front rest, ps = front ++ p :: rest ∧ front.length = i ∧
    Covers p x ∧ ∀ a ∈ rest, ¬ Covers a x

def writer (x : Nat) : List Patch → Option (Nat × Patch)
  | [] => none
  | p::ps => match writer x ps with
    | some (i,a) => some (i+1,a)
    | none => if p.addr ≤ x ∧ x < p.addr+8 then some (0,p) else none

variable {mem : Memory} {ps : List Patch} {p : Patch} {q : Query} {qs : List Query}
  {i j x : Nat}

theorem writer_none : writer x ps = none ↔ ∀ a ∈ ps, ¬ Covers a x := by
  induction ps with
  | nil => simp [writer]
  | cons p ps ih =>
    cases hit : writer x ps with
    | none =>
      rw [List.forall_mem_cons,← ih]
      simp [writer,hit,Covers]
    | some pair =>
      obtain ⟨j,a⟩ := pair
      simp [writer,hit,List.forall_mem_cons,← ih]

theorem writer_iff : writer x ps = some (i,p) ↔ Latest ps x i p := by
  constructor
  · induction ps generalizing i with
    | nil => simp [writer]
    | cons a ps ih =>
      intro hit
      rw [writer] at hit
      cases eq : writer x ps with
      | none =>
        simp only [eq] at hit
        split at hit
        · rename_i h
          cases hit
          exact ⟨[],ps,rfl,rfl,h,writer_none.mp eq⟩
        · contradiction
      | some pair =>
        obtain ⟨j,b⟩ := pair
        rw [eq] at hit
        cases hit
        obtain ⟨l,r,rfl,len,cover,away⟩ := ih eq
        exact ⟨a::l,r,rfl,by simp [len],cover,away⟩
  · rintro ⟨l,r,rfl,rfl,cover,away⟩
    induction l with
    | nil => simp [writer,writer_none.mpr away,show p.addr ≤ x ∧ x < p.addr+8 from cover]
    | cons a l ih => rw [List.cons_append,writer,ih]; rfl

theorem Latest.writes (hit : Latest ps x i p) (mem : Memory) :
    applyAll mem ps x = byte p x := by
  obtain ⟨l,r,eq,_,cover,away⟩ := hit
  exact PageOrder.Last.writes ⟨l,r,eq,cover,away⟩ mem

/-- Read the initial byte only for a touched address within the window. -/
private def differs (mem : Memory) (q : Query) (x : Nat) : Bool :=
  if q.window.start ≤ x ∧ x < q.window.start+q.window.size then
    match writer x q.prior with
    | none => false
    | some (_,p) => decide (byte p x ≠ mem x)
  else false

private def failures (mem : Memory) (q : Query) : List Nat :=
  (q.prior.flatMap fun p => (List.range 8).map (p.addr + ·)).filter (differs mem q)

private theorem failures_iff : x ∈ failures mem q ↔
    q.window.start ≤ x ∧ x < q.window.start+q.window.size ∧
    applyAll mem q.prior x ≠ mem x := by
  rw [failures,List.mem_filter]
  by_cases inside : q.window.start ≤ x ∧ x < q.window.start+q.window.size
  · cases eq : writer x q.prior with
    | none => simp [differs,inside,eq,DataPlan.frame mem (writer_none.mp eq)]
    | some pair =>
      obtain ⟨i,p⟩ := pair
      have latest := writer_iff.mp eq
      rw [latest.writes]
      obtain ⟨l,r,tail,_,cover,_⟩ := latest
      have hit : p ∈ q.prior := by simp [tail]
      have member : x ∈ q.prior.flatMap (fun a => (List.range 8).map (a.addr + ·)) := by
        refine List.mem_flatMap.mpr ⟨p,hit,List.mem_map.mpr ⟨x-p.addr,?_,?_⟩⟩
        · unfold Covers at cover
          exact List.mem_range.mpr (by omega)
        · exact Nat.add_sub_cancel' cover.1
      simp [member,differs,inside,eq,inside.1,inside.2]
  · unfold differs
    rw [if_neg inside]
    simp only [Bool.false_eq_true,and_false,false_iff]
    exact fun ⟨lo,hi,_⟩ => inside ⟨lo,hi⟩

private theorem no_failure : (failures mem q).min? = none ↔ Same mem q := by
  rw [List.min?_eq_none_iff,List.eq_nil_iff_forall_not_mem]
  simp only [failures_iff]
  constructor
  · intro safe j lt
    exact Decidable.not_not.mp (fun ne => safe (q.window.start+j) ⟨by omega,by omega,ne⟩)
  · rintro safe a ⟨lo,hi,ne⟩
    have eq := safe (a-q.window.start) (by omega)
    rw [Nat.add_sub_cancel' lo] at eq
    exact ne eq

structure Evidence where
  index : Nat
  offset : Nat
  writer : Nat
  patch : Patch
  deriving Repr, DecidableEq

private def blame (mem : Memory) (q : Query) : Option Evidence := do
  let x ← (failures mem q).min?
  let (i,p) ← writer x q.prior
  return ⟨0,x-q.window.start,i,p⟩

def diagnose (mem : Memory) : List Query → Option Evidence
  | [] => none
  | q :: qs => match blame mem q with
    | some e => some e
    | none => (diagnose mem qs).map fun e => {e with index := e.index+1}

def check (mem : Memory) (qs : List Query) := (diagnose mem qs).isNone

/-- The first difference has both a read position and an exact last writer. -/
def Exposes (mem : Memory) (qs : List Query) (e : Evidence) :=
  ∃ q, qs[e.index]? = some q ∧ (∀ r ∈ qs.take e.index, Same mem r) ∧
    e.offset < q.window.size ∧
    (∀ j < e.offset, applyAll mem q.prior (q.window.start+j) = mem (q.window.start+j)) ∧
    Latest q.prior (q.window.start+e.offset) e.writer e.patch ∧
    byte e.patch (q.window.start+e.offset) ≠ mem (q.window.start+e.offset)

variable {e : Evidence}

private theorem blame_none : blame mem q = none ↔ Same mem q := by
  rw [← no_failure]
  cases hit : (failures mem q).min? with
  | none => simp [blame,hit]
  | some x =>
    cases eq : writer x q.prior with
    | none =>
      have bad := (failures_iff.mp (List.min?_eq_some_iff'.mp hit).1).2.2
      exact False.elim (bad (DataPlan.frame _ (writer_none.mp eq)))
    | some pair =>
      obtain ⟨i,p⟩ := pair
      simp [blame,hit,eq]

private theorem blame_some (hit : blame mem q = some e) :
    Exposes mem (q::qs) e := by
  obtain ⟨x,first,rest⟩ := Option.bind_eq_some.mp hit
  obtain ⟨⟨i,p⟩,last,result⟩ := Option.bind_eq_some.mp rest
  cases result
  obtain ⟨bad,least⟩ := List.min?_eq_some_iff'.mp first
  obtain ⟨lo,hi,ne⟩ := failures_iff.mp bad
  have latest := writer_iff.mp last
  rw [latest.writes] at ne
  refine ⟨q,by simp,by simp,?_,?_,?_,?_⟩
  · dsimp; omega
  · intro j lt
    dsimp only at lt
    apply Decidable.not_not.mp
    intro diff
    have small := least (q.window.start+j) (failures_iff.mpr ⟨by omega,by omega,diff⟩)
    omega
  · simpa only [Nat.add_sub_cancel' lo] using latest
  · simpa only [Nat.add_sub_cancel' lo] using ne

theorem diagnosed (hit : diagnose mem qs = some e) : Exposes mem qs e := by
  induction qs generalizing e with
  | nil => contradiction
  | cons q qs ih =>
    cases eq : blame mem q with
    | some bad =>
      simp only [diagnose,eq,Option.some.injEq] at hit
      exact hit ▸ blame_some eq
    | none =>
      cases scan : diagnose mem qs with
      | none => simp [diagnose,eq,scan] at hit
      | some bad =>
        simp only [diagnose,eq,scan,Option.map_some,Option.some.injEq] at hit
        cases hit
        obtain ⟨r,atRead,before,detail⟩ := ih scan
        refine ⟨r,by simpa using atRead,?_,detail⟩
        rw [List.take_succ_cons,List.forall_mem_cons]
        exact ⟨blame_none.mp eq,before⟩

theorem counterexample (bad : check mem qs = false) :
    ∃ e, diagnose mem qs = some e ∧ Exposes mem qs e := by
  cases hit : diagnose mem qs with
  | none => simp [check,hit] at bad
  | some e => exact ⟨e,rfl,diagnosed hit⟩

theorem check_iff : check mem qs = true ↔ ∀ q ∈ qs, ∀ j < q.window.size,
    applyAll mem q.prior (q.window.start+j) = mem (q.window.start+j) := by
  change check mem qs = true ↔ ∀ q ∈ qs, Same mem q
  rw [check,Option.isNone_iff_eq_none]
  induction qs with
  | nil => simp [diagnose]
  | cons q qs ih =>
    rw [List.forall_mem_cons,← blame_none,← ih]
    cases eq : blame mem q <;> simp [diagnose,eq]

theorem fetches_iff (mapped : Mapped mem qs) :
    check mem qs = true ↔ ∀ q ∈ qs, fetch (applyAll mem q.prior) q.window.start q.window.size =
      fetch mem q.window.start q.window.size := by
  rw [check_iff]
  constructor
  · exact fun ok q member => fetch_congr (ok q member)
  · intro all q member j lt
    obtain ⟨bs,read⟩ := mapped q member
    obtain ⟨len,before⟩ := fetch_iff.mp read
    have after := (fetch_iff.mp ((all q member).trans read)).2
    have bound : j < bs.length := by rwa [len]
    exact (after j bound).trans (before j bound).symm

/-- No byte agreement is required of an earlier writer that another
write masks before the read. -/
theorem last_iff : check mem qs = true ↔
    ∀ q ∈ qs, ∀ j < q.window.size, ∀ i p, Latest q.prior (q.window.start+j) i p →
      byte p (q.window.start+j) = mem (q.window.start+j) := by
  rw [check_iff]
  constructor
  · exact fun same q h j lt _ _ last => (last.writes mem).symm.trans (same q h j lt)
  · intro ok q h j lt
    cases hit : writer (q.window.start+j) q.prior with
    | none => exact DataPlan.frame _ (writer_none.mp hit)
    | some pair =>
      obtain ⟨i,p⟩ := pair
      have last := writer_iff.mp hit
      exact (last.writes mem).trans (ok q h j lt i p last)

private theorem defined (full : ∀ k < i, mem (x+k) ≠ none) :
    ∃ bs, fetch mem x i = some bs := by
  induction i generalizing x with
  | zero => exact ⟨[],rfl⟩
  | succ n ih =>
    obtain ⟨a,head⟩ := Option.ne_none_iff_exists'.mp (full 0 (Nat.succ_pos _))
    have rest (k : Nat) (lt : k < n) : mem (x+1+k) ≠ none := by
      simpa only [Nat.add_assoc,Nat.add_comm 1 k] using full (k+1) (Nat.succ_lt_succ lt)
    obtain ⟨tail,ok⟩ := ih rest
    exact ⟨a :: tail,by simp [fetch,show mem x = some a from head,ok]⟩

theorem Exposes.changed (bad : Exposes mem qs e) (mapped : Mapped mem qs) :
    ∃ q before after, qs[e.index]? = some q ∧
      fetch mem q.window.start q.window.size = some before ∧
      fetch (applyAll mem q.prior) q.window.start q.window.size = some after ∧
      before[e.offset]? ≠ after[e.offset]? ∧
      ∀ r ∈ qs.take e.index, fetch (applyAll mem r.prior) r.window.start r.window.size =
        fetch mem r.window.start r.window.size := by
  obtain ⟨q,member,earlier,lt,_,last,ne⟩ := bad
  obtain ⟨before,old⟩ := mapped q (List.mem_of_getElem? member)
  obtain ⟨len,left⟩ := fetch_iff.mp old
  have full (j : Nat) (h : j < q.window.size) : mem (q.window.start+j) ≠ none := by
    have small : j < before.length := by rwa [len]
    rw [left j small,List.getElem?_eq_getElem small]
    exact Option.some_ne_none _
  obtain ⟨after,new⟩ := defined (PageOrder.backed full q.prior)
  obtain ⟨size,right⟩ := fetch_iff.mp new
  refine ⟨q,before,after,member,old,new,?_,fun r h => fetch_congr (earlier r h)⟩
  rw [← left _ (by rwa [len]),← right _ (by rwa [size]),last.writes]
  exact Ne.symm ne

/-- A store after use does not affect that read. A temporary difference
restored before the next read is also invisible. Checking all prefixes
of all permutations would reject both. -/
theorem masked :
    let zero : Memory := fun _ => some 0
    let w : Window := ⟨14,2⟩
    let a : Patch := ⟨8,2^56⟩
    let b : Patch := ⟨15,0⟩
    LiveConflict.check zero [w] [a,b] = false ∧
    check zero [⟨[],w⟩,⟨[a,b],w⟩] = true ∧
    check zero [⟨[],w⟩,⟨[a],w⟩,⟨[a,b],w⟩] = false ∧
    diagnose zero [⟨[],w⟩,⟨[a],w⟩,⟨[a,b],w⟩] = some ⟨1,1,0,a⟩ := by decide

/-- The lowest changed address can come from an earlier patch than
another changed byte. Identical repeated writes retain distinct indices. -/
theorem repeated :
    let zero : Memory := fun _ => some 0
    let a : Patch := ⟨8,2^56⟩
    let b : Patch := ⟨16,1⟩
    diagnose zero [⟨[b],⟨99,1⟩⟩,⟨[b,a,a,b],⟨14,4⟩⟩] = some ⟨1,1,2,a⟩ := by decide

end AbiLean.PhaseLast
