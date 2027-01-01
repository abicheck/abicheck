/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedHistory
import AbiLean.TimedWords

/-!
# Expanding the two word edits to byte writes

Each command completes its two ordered four-byte updates before
another command can start. There are no probes within an update.
Key zero in the page model is local to the projected provider.
-/
namespace AbiLean.TimedPayload
open TimedSession
open TimedPage (Event patches files)
open LifetimeVM (Files)
open GnuImage (Raw)

def four (off a : Nat) : List Event :=
  [.file 0 off (UInt8.ofNat a),.file 0 (off+1) (UInt8.ofNat (a/256)),
   .file 0 (off+2) (UInt8.ofNat (a/256/256)),.file 0 (off+3) (UInt8.ofNat (a/256/256/256))]

def pair (a b : Nat) := four 8188 a ++ four 8192 b

def emit (k : Key) : Command → List Event
  | .write a b => if k = .old then pair a b else []
  | _ => []

def edits (k : Key) (rows : List Row) := rows.flatMap (fun row => emit k row.1)

def words (store : Files UInt8) : Pair :=
  (TimedWords.word (store 0) 8188,TimedWords.word (store 0) 8192)

def initial (o : Raw) : Files UInt8 := fun _ i => o[i]?.getD 0

def atOpen (o : Raw) (k : Key) (pre : List Row) : LifetimeVM.State UInt8 :=
  {LifetimeVM.initial (fun _ => 0) with files := files (initial o) (edits k pre)}

variable {l r : Raw} {fs : Images} {s t : State} {xs : List Row} {row : Row}
  {a b : Nat} {p : Lease}

theorem as_words (store : Files UInt8) (ha : a < 2^32) (hb : b < 2^32) :
    words (files store (pair a b)) = (a,b) := by
  change (DsoLoad.littleEndian (DataMemory.encode a 4),
    DsoLoad.littleEndian (DataMemory.encode b 4)) = (a,b)
  rw [DataMemory.encode_value (v := a) (n := 4) ha,DataMemory.encode_value (v := b) (n := 4) hb]

theorem only (k : Key) (xs : List Row) : patches (edits k xs) = [] := by
  induction xs with
  | nil => rfl
  | cons row xs ih =>
    have h : patches (emit k row.1) = [] := by
      cases row.1 <;> cases k <;> rfl
    rw [show edits k (row :: xs) = emit k row.1 ++ edits k xs from rfl,
      TimedPage.patches_append,h,ih]; rfl

theorem edits_bound (k : Key) (xs : List Row) {i j : Nat} {v : UInt8}
    (mem : Event.file i j v ∈ edits k xs) :
    k = .old ∧ i = 0 ∧ 8188 ≤ j ∧ j < 8196 := by
  obtain ⟨a,_,hit⟩ := List.mem_flatMap.mp mem
  obtain ⟨cmd,ans⟩ := a
  cases cmd <;> simp only [emit] at hit <;> try contradiction
  split at hit
  · rename_i key
    simp [pair,four] at hit
    exact ⟨key,by omega⟩
  · contradiction

theorem updated (k : Key) (one : Step l r fs s row t) (m : Files UInt8)
    (eq : words m = backing (fs k) k s.old) :
    words (files m (emit k row.1)) = backing (fs k) k t.old := by
  cases one with
  | publish | call | close => exact eq
  | acquire _ _ _ => unfold bindResult; split <;> exact eq
  | write ha hb =>
    cases k with
    | old => exact as_words m ha hb
    | _ => exact eq

theorem replay (k : Key) (run : Run l r fs s xs t) (m : Files UInt8)
    (eq : words m = backing (fs k) k s.old) :
    words (files m (edits k xs)) = backing (fs k) k t.old := by
  induction run generalizing m with
  | nil => exact eq
  | @cons s u t row xs one _ ih =>
    rw [show edits k (row :: xs) = emit k row.1 ++ edits k xs from rfl,
      TimedPage.files_append]
    exact ih _ (updated k one _ eq)

theorem prepared (k : Key) (run : Run l r fs start xs t) :
    words (atOpen (fs k) k xs).files = backing (fs k) k t.old :=
  replay k run (initial (fs k)) (by cases k <;> rfl)

end AbiLean.TimedPayload
