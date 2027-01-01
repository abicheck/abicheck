/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimePatches

/-!
# Interleaving backing writes and private relocation stores

The mappings are fixed. Each patch is one serialized event, including
when its eight bytes straddle a page boundary. File writes use the
total backing store of LifetimeVM. A caller modeling a concrete file
must separately justify the writable offsets and the patch accesses.
-/
namespace AbiLean.TimedPage
open LifetimeVM (State Files Page peek page write)
open LifetimePatches (replay Untouched)
open LifetimePage (Follows follows)
open LifetimeHandles (put)
open DataPlan (Patch applyAll)

inductive Event where
  | file (key off : Nat) (value : UInt8)
  | patch (p : Patch)
  deriving Repr, DecidableEq

def run (s : State UInt8) : List Event → State UInt8
  | [] => s
  | .file k i x :: xs => run (write s k i x) xs
  | .patch p :: xs => run (replay s [p]) xs

def files (fs : Files UInt8) : List Event → Files UInt8
  | [] => fs
  | .file k i x :: xs => files (put fs k (put (fs k) i x)) xs
  | .patch _ :: xs => files fs xs

def patches : List Event → List Patch
  | [] => []
  | .file _ _ _ :: xs => patches xs
  | .patch p :: xs => p :: patches xs

instance (a : Nat) (ps : List Patch) : Decidable (Untouched a ps) := by
  unfold Untouched
  infer_instance

/-- Stop just before the first private store to any byte of this page. -/
def before (a : Nat) : List Event → List Event
  | [] => []
  | .file k i x :: xs => .file k i x :: before a xs
  | .patch p :: xs => if Untouched a [p] then .patch p :: before a xs else []

theorem run_append (s : State UInt8) (xs ys : List Event) :
    run s (xs ++ ys) = run (run s xs) ys := by
  induction xs generalizing s with
  | nil => rfl
  | cons e xs ih => cases e <;> exact ih _

theorem patches_append (xs ys : List Event) :
    patches (xs ++ ys) = patches xs ++ patches ys := by
  induction xs with
  | nil => rfl
  | cons e xs ih =>
    cases e with
    | file => exact ih
    | patch p => exact congrArg (List.cons p) ih

theorem files_append (fs : Files UInt8) (xs ys : List Event) :
    files fs (xs ++ ys) = files (files fs xs) ys := by
  induction xs generalizing fs with
  | nil => rfl
  | cons e xs ih => cases e <;> exact ih _

theorem run_files (s : State UInt8) (xs : List Event) :
    (run s xs).files = files s.files xs := by
  induction xs generalizing s with
  | nil => rfl
  | cons e xs ih =>
    cases e with
    | file => exact ih _
    | patch p => rw [run, ih, LifetimePatches.same_files, files]

variable {s : State UInt8} {a k off : Nat} {r : Page UInt8} {xs : List Event}

/-- File contents change only at the given key and offset. -/
theorem files_unchanged (fs : Files UInt8) (none : ∀ x, Event.file k off x ∉ xs) :
    files fs xs k off = fs k off := by
  induction xs generalizing fs with
  | nil => rfl
  | cons e xs ih =>
    have tail := fun x h => none x (List.mem_cons_of_mem _ h)
    cases e with
    | patch => exact ih _ tail
    | file j i x =>
      rw [files, ih _ tail]
      by_cases key : k = j
      · subst j
        have different : off ≠ i := by
          rintro rfl
          exact none x (List.mem_cons_self _ _)
        simp [put, different]
      · simp [put, key]

theorem files_last (fs : Files UInt8) (prior : List Event) (value : UInt8)
    (none : ∀ x, Event.file k off x ∉ xs) :
    files fs (prior ++ .file k off value :: xs) k off = value := by
  rw [files_append, files, files_unchanged _ none]
  simp [put]

private theorem mapped_bytes (hit : s.pages (page a) = some r) (b : Nat)
    (vs : List UInt8) : ∃ t, (LifetimePatches.putBytes s b vs).pages (page a) = some t := by
  induction vs generalizing b s r with
  | nil => exact ⟨_,hit⟩
  | cons v vs ih =>
    obtain ⟨_,next⟩ := (LifetimePatches.deposited hit b v).1
    exact ih next (b+1)

theorem mapped_after (hit : s.pages (page a) = some r) (p : Patch) :
    ∃ t, (replay s [p]).pages (page a) = some t :=
  mapped_bytes hit p.addr (DataMemory.encode p.value 8)

/-- Once private, this byte evolves solely under relocation writes to it. -/
theorem frozen (xs : List Event) (hit : s.pages (page a) = some r)
    (detached : ∀ j i, ¬ Follows s a j i) (m : DataMemory.Memory)
    (eq : peek s a = m a) :
    peek (run s xs) a = applyAll m (patches xs) a := by
  induction xs generalizing s m r with
  | nil => exact eq
  | cons e xs ih =>
    cases e with
    | file j i x =>
      have same : peek (write s j i x) a = peek s a := by
        apply Decidable.byContradiction
        intro h
        exact detached j i (LifetimePage.change_iff.mp h).1
      exact ih (s := write s j i x) hit detached m (same.trans eq)
    | patch p =>
      obtain ⟨_,mapped⟩ := mapped_after hit p
      have later : ∀ j i, ¬ Follows (replay s [p]) a j i := by
        intro j i h
        exact detached j i ((LifetimePatches.clean_iff ..).mp h).1
      exact ih mapped later _ (LifetimePatches.byte hit [p] m eq)

private theorem same_byte (ps : List Patch) {l r : DataMemory.Memory} (eq : l a = r a) :
    applyAll l ps a = applyAll r ps a := by
  induction ps generalizing l r with
  | nil => exact eq
  | cons p ps ih =>
    rw [applyAll, applyAll]
    apply ih
    simp only [DataMemory.write, eq]

/-- A clean byte takes its backing value at the first relocation to
its page, or at the end if none occurs. The patch subsequence then
accounts for every overwrite of that byte, with no disjointness premise. -/
theorem byte (h : Follows s a k off) :
    peek (run s xs) a =
      applyAll (fun _ => some (files s.files (before a xs) k off)) (patches xs) a := by
  induction xs generalizing s with
  | nil => exact follows h
  | cons e xs ih =>
    cases e with
    | file j i x => exact ih (s := write s j i x) h
    | patch p =>
      rw [run, before, patches, applyAll]
      split
      · rename_i clean
        have later := (LifetimePatches.clean_iff s [p] a k off).mpr ⟨h,clean⟩
        rw [ih later, LifetimePatches.same_files, files]
        have away : a < p.addr ∨ p.addr + 8 ≤ a := by
          apply Decidable.byContradiction
          intro inside
          have ne := clean p (by simp) (a-p.addr) (by omega)
          exact ne (congrArg page (by omega))
        apply same_byte
        rw [DataMemory.unchanged _ _ away]
      · rename_i touch
        have value := follows h
        obtain ⟨r,hit,_⟩ := h
        obtain ⟨_,mapped⟩ := mapped_after hit p
        have detached : ∀ j i, ¬ Follows (replay s [p]) a j i := by
          intro j i f
          exact touch ((LifetimePatches.clean_iff ..).mp f).2
        exact frozen xs mapped detached _
          (LifetimePatches.byte hit [p] (fun _ => some (s.files k off)) value)

theorem clean_iff :
    Follows (run s xs) a k off ↔ Follows s a k off ∧ Untouched a (patches xs) := by
  induction xs generalizing s with
  | nil => simp [run, patches, Untouched]
  | cons e xs ih =>
    cases e with
    | file j i x => exact ih (s := write s j i x)
    | patch p =>
      rw [run, ih, LifetimePatches.clean_iff, patches]
      simp [Untouched, and_assoc]

theorem before_append (a : Nat) (xs ys : List Event) :
    before a (xs ++ ys) =
      if Untouched a (patches xs) then xs ++ before a ys else before a xs := by
  induction xs with
  | nil => simp [before, patches, Untouched]
  | cons e xs ih =>
    cases e with
    | file k i x =>
      rw [List.cons_append, before, patches, before, List.cons_append, ih]
      split <;> rfl
    | patch p =>
      have touch : Untouched a (p :: patches xs) ↔
          Untouched a [p] ∧ Untouched a (patches xs) := by simp [Untouched]
      rw [List.cons_append, before, patches, before, List.cons_append, ih]
      by_cases clean : Untouched a [p]
      · simp [touch, clean]
        split <;> rfl
      · simp [touch, clean]

end AbiLean.TimedPage
