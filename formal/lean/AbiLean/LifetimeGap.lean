/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeSymbolic
import AbiLean.DataMemory
import AbiLean.FiniteViews

/-!
# In-place changes hidden by two snapshots

The action names, addresses and order are public. The payload bytes of
the intervening writes and the result of the middle probe are hidden.
There is no private store. Both clean mappings and the live descriptor
are preserved. This is a serialized history with eight byte writes,
without any assumption about atomic multi-byte operations.
-/
namespace AbiLean.LifetimeGap
open LifetimeVM
open LifetimeHandles (put)
open DataMemory (encode)
open DsoLoad (littleEndian)

abbrev Source := Files UInt8
abbrev Values := Atom → UInt8

def sizes : Sizes := fun k => if k = 1 then 13088 else 0

def setup : List Action :=
  [.handle (.publish 1 1), .handle (.acquire 1 3),
   .map 3 0x400000 16384 0, .map 3 0x401000 12288 0]

def probe : List Action :=
  [.read 0x402ffc, .read 0x402ffd, .read 0x402ffe, .read 0x402fff]

def update (i : Nat) : List Action :=
  [.write 3 8188 i, .write 3 8189 (i+1), .write 3 8190 (i+2), .write 3 8191 (i+3)]

def body := probe ++ update 0 ++ probe ++ update 4 ++ probe

def script := setup ++ body

def inputs (f : Source) (x : Nat) : Values
  | .initial k off => f k off
  | .input i => if i < 4 then (encode x 4)[i]?.getD 0 else f 1 (8188 + (i-4))

def original (f : Source) : List UInt8 := [f 1 8188, f 1 8189, f 1 8190, f 1 8191]

def samples (f : Source) (x : Nat) :=
  (original f ++ encode x 4 ++ original f).map some

/-- The last four probes observe the restoration writes, rather than
the initial source atoms even though the byte values agree. -/
theorem sources :
    LifetimeSymbolic.sources sizes script =
      some [some (.initial 1 8188), some (.initial 1 8189),
        some (.initial 1 8190), some (.initial 1 8191),
        some (.input 0), some (.input 1), some (.input 2), some (.input 3),
        some (.input 4), some (.input 5), some (.input 6), some (.input 7)] := by
  rfl

theorem observed (f : Source) (x : Nat) :
    observe sizes (inputs f x) script = some (samples f x) := by
  rw [LifetimeSymbolic.substitute,sources]
  rfl

def mapped (f : Source) : State UInt8 :=
  let h : LifetimeHandles.State :=
    ⟨put (fun _ => none) 1 (some 1), put (fun _ => none) 3 (some ⟨0,1⟩), 1⟩
  let s : State UInt8 := ⟨h, f, fun _ => none, 0, []⟩
  install (install s ⟨0,1⟩ 0x400000 16384 0) ⟨0,1⟩ 0x401000 12288 0

theorem started (f : Source) (x : Nat) :
    run sizes (inputs f x) (initial (inputs f x)) setup = some (mapped f) := by
  rfl

private def store4 (s : State UInt8) (b : Nat → UInt8) :=
  write (write (write (write s 1 8188 (b 0)) 1 8189 (b 1)) 1 8190 (b 2)) 1 8191 (b 3)

private theorem undo (s : State UInt8) (b : Nat → UInt8) :
    store4 (store4 s b) (fun i => s.files 1 (8188+i)) = s := by
  cases s
  simp only [store4,write,State.mk.injEq,true_and,and_true]
  funext k i
  by_cases key : k = 1
  · subst k
    by_cases d : i = 8191
    · subst i; rfl
    by_cases c : i = 8190
    · subst i; rfl
    by_cases a : i = 8188
    · subst i; rfl
    by_cases e : i = 8189
    · subst i; rfl
    simp [put,a,e,c,d]
  · simp [put,key]

private def patch (f : Source) (v : Values) (i : Nat) : Source :=
  (store4 (mapped f) (fun j => v (.input (i+j)))).files

private def logging (f : Source) (r : List (Option UInt8)) : State UInt8 :=
  {mapped f with rev := r}

private theorem probe_step (f : Source) (v : Values) (r : List (Option UInt8)) :
    run sizes v (logging f r) probe =
      some (logging f (((original f).map some).reverse ++ r)) := by
  simp (config := {decide := true}) [probe,run,step,logging,mapped,install,page,
    InFile,sizes,Page.byte,original]

private theorem put_step (f : Source) (v : Values) (r : List (Option UInt8)) (i : Nat) :
    run sizes v (logging f r) (update i) =
      some (logging (patch f v i) r) := by rfl

private theorem patched (f : Source) (x : Nat) :
    original (patch f (inputs f x) 0) = encode x 4 := by rfl

private theorem repaired (f : Source) (x : Nat) :
    patch (patch f (inputs f x) 0) (inputs f x) 4 = f := by
  exact congrArg State.files (undo (mapped f) (fun i => inputs f x (.input (0+i))))

private theorem join {v : Values} {s t u : State UInt8} {a b : List Action}
    (left : run sizes v s a = some t) (right : run sizes v t b = some u) :
    run sizes v s (a ++ b) = some u := by
  rw [LifetimeVM.append,left,Option.some_bind,right]

theorem restored (f : Source) (x : Nat) :
    run sizes (inputs f x) (mapped f) body =
      some {(mapped f) with rev := (samples f x).reverse} := by
  let v := inputs f x
  have r1 := probe_step f v []
  have r2 := join r1 (put_step _ _ _ 0)
  have r3 := join r2 (probe_step _ _ _)
  have r4 := join r3 (put_step _ _ _ 4)
  have r5 := join r4 (probe_step _ _ _)
  unfold v at r5
  rw [repaired,patched] at r5
  simp only [samples,List.map_append,List.reverse_append,List.append_assoc]
  simp only [List.append_nil] at r5
  exact r5

/-- Keep all physical state, including file contents for every key,
all handles, all pages and the mapping counter. The log retains the
operations and the initial and final probes. The accumulated transcript
of probes is not itself physical state. -/
structure Snapshots where
  actions : List Action
  before : State UInt8
  after : State UInt8
  first : List (Option UInt8)
  last : List (Option UInt8)

def endpoints (v : Values) : Option Snapshots :=
  (run sizes v (initial v) setup).bind fun s =>
  (run sizes v s body).bind fun t =>
  let trace := t.rev.reverse
  some ⟨script,s,{t with rev := []},trace.take 4,trace.drop 8⟩

def fixed (f : Source) : Snapshots :=
  ⟨script,mapped f,mapped f,(original f).map some,(original f).map some⟩

/-- Recover the transient little-endian word from the middle four
actual read results. -/
def word (v : Values) : Option Nat := do
  let rows ← observe sizes v script
  DataMemory.load (fun j => rows[j]?.join) 4 4

theorem endpoints_eq (f : Source) (x : Nat) :
    endpoints (inputs f x) = some (fixed f) := by
  unfold endpoints
  refine Option.bind_eq_some.mpr ⟨_,started f x,?_⟩
  exact Option.bind_eq_some.mpr ⟨_,restored f x,rfl⟩

theorem attained (f : Source) {x : Nat} (fit : x < 2^32) :
    endpoints (inputs f x) = some (fixed f) ∧ word (inputs f x) = some x := by
  refine ⟨endpoints_eq f x,?_⟩
  rw [word,observed]
  exact (show _ = some (littleEndian (encode x 4)) from rfl).trans
    (congrArg some (DataMemory.encode_value (n := 4) fit))

/-- In contrast, retaining the four intermediate write bytes is enough
for every assignment, even when the restoration values are different. -/
def payload (v : Values) :=
  littleEndian [v (.input 0),v (.input 1),v (.input 2),v (.input 3)]

theorem word_eq (v : Values) : word v = some (payload v) := by
  rw [word,LifetimeSymbolic.substitute,sources]
  rfl

theorem payload_lt (v : Values) : payload v < 2^32 := by
  have h := DataMemory.load_bound [v (.input 0),v (.input 1),v (.input 2),v (.input 3)]
  rw [show [v (.input 0),v (.input 1),v (.input 2),v (.input 3)].length = 4 from rfl,
    show (256:Nat)^4 = 2^32 by decide] at h
  exact h

theorem range_iff (f : Source) (x : Nat) :
    (∃ v, endpoints v = some (fixed f) ∧ word v = some x) ↔ x < 2^32 := by
  constructor
  · rintro ⟨v,_,ok⟩
    rw [word_eq] at ok
    cases ok
    exact payload_lt v
  · exact fun fit => ⟨_,attained f fit⟩

/-- No endpoint-only test can even recognize preservation of the
original word on this family of legal histories. -/
theorem no_decision (f : Source) :
    ¬ ∃ judge : Snapshots → Prop, ∀ v x, endpoints v = some (fixed f) → word v = some x →
      (judge (fixed f) ↔ x = littleEndian (original f)) := by
  rintro ⟨judge,correct⟩
  let x := littleEndian (original f)
  let y := if x = 0 then 1 else 0
  have fit : x < 2^32 := by
    have h := DataMemory.load_bound (original f)
    rw [show (original f).length = 4 from rfl,show (256:Nat)^4 = 2^32 by decide] at h
    exact h
  have diff : y ≠ x := by unfold y; split <;> omega
  obtain ⟨v,first,a⟩ := (range_iff f x).mpr fit
  obtain ⟨w,last,b⟩ := (range_iff f y).mpr (by unfold y; split <;> decide)
  exact diff ((correct w _ last b).mp ((correct v _ first a).mpr rfl))

/-- The decoder sees both endpoints and an arbitrary finite additional
measurement. The lower bound already holds for one fixed pair of
snapshots, even with an arbitrary measurement of the entire assignment. -/
def Possible (f : Source) (n : Nat) :=
  ∃ (meter : Values → Fin n) (decode : Snapshots → Fin n → Nat),
    ∀ v x, endpoints v = some (fixed f) → word v = some x →
      decode (fixed f) (meter v) = x

private theorem capacity {n total : Nat} (lookup : Nat → Nat)
    (cover : ∀ x ∈ List.range total, x ∈ (List.range n).map lookup) : total ≤ n := by
  simpa using FiniteViews.cardinality (List.nodup_range total) cover

theorem possible_iff (f : Source) (n : Nat) : Possible f n ↔ 2^32 ≤ n := by
  constructor
  · rintro ⟨meter,decode,ok⟩
    let lookup := fun j : Nat => if h : j < n then decode (fixed f) ⟨j,h⟩ else 0
    apply capacity lookup
    intro x mem
    obtain ⟨v,start,hit⟩ := (range_iff f x).mpr (List.mem_range.mp mem)
    refine List.mem_map.mpr ⟨(meter v).val,List.mem_range.mpr (meter v).isLt,?_⟩
    simp only [lookup,dif_pos (meter v).isLt,Fin.eta]
    exact ok _ _ start hit
  · intro bound
    refine ⟨fun v => ⟨payload v,Nat.lt_of_lt_of_le (payload_lt v) bound⟩,
      fun _ j => j.val,?_⟩
    intro v x _ hit
    exact Option.some.inj ((word_eq v).symm.trans hit)

theorem bits_iff (f : Source) (k : Nat) : Possible f (2^k) ↔ 32 ≤ k :=
  (possible_iff _ _).trans (Nat.pow_le_pow_iff_right (by decide))

end AbiLean.LifetimeGap
