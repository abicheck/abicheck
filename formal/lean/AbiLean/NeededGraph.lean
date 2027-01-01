/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoLoad

/-!
# Ordered transitive dependencies

Read a name's dependencies in their declared order, using the first row for
that name. A missing row yields no children. The requested name still appears
in the output, so a missing object is visible to the next stage.
-/
namespace AbiLean.NeededGraph
open DsoLoad (Bytes)

abbrev Graph := List (Bytes × List Bytes)

def edges (g : Graph) (x : Bytes) : List Bytes := (g.lookup x).getD []

inductive Reachable (g : Graph) (roots : List Bytes) : Bytes → Prop
  | root {x} : x ∈ roots → Reachable g roots x
  | step {parent x} : Reachable g roots parent → x ∈ edges g parent → Reachable g roots x

/-- A finite FIFO run relates the seen names, pending queue and emitted names.
Only the head of the queue is examined. A new name emits exactly once. -/
inductive FIFO (g : Graph) : List Bytes → List Bytes → List Bytes → Prop
  | done {seen} : FIFO g seen [] []
  | skip {seen x tail out} : x ∈ seen → FIFO g seen tail out → FIFO g seen (x :: tail) out
  | visit {seen x tail out} : x ∉ seen → FIFO g (x :: seen) (tail ++ edges g x) out →
      FIFO g seen (x :: tail) (x :: out)

def Traversal (g : Graph) (roots xs : List Bytes) : Prop := FIFO g [] roots xs

/-- Count all edges with unvisited sources, including shadowed rows. -/
private def remaining : Graph → List Bytes → Nat
  | [], _ => 0
  | (x, children) :: g, seen =>
    remaining g seen + if x ∈ seen then 0 else children.length

private theorem consumes (g : Graph) (seen : List Bytes) (x : Bytes) (fresh : x ∉ seen) :
    remaining g (x :: seen) + (edges g x).length ≤ remaining g seen := by
  induction g with
  | nil => simp [remaining, edges]
  | cons pair g ih =>
    obtain ⟨y, children⟩ := pair
    by_cases eq : x = y
    · subst y
      simp [remaining, edges, fresh]
      omega
    · have ne : (x == y) = false := by simp [eq]
      simp [remaining, edges, List.lookup_cons, ne, Ne.symm eq] at ih ⊢
      omega

private def walk (g : Graph) (seen queue : List Bytes) : List Bytes :=
  match queue with
  | [] => []
  | x :: tail =>
    if x ∈ seen then walk g seen tail
    else x :: walk g (x :: seen) (tail ++ edges g x)
termination_by remaining g seen + queue.length
decreasing_by
  · simp
  · rename_i fresh
    have := consumes g seen x fresh
    simp only [List.length_cons, List.length_append]
    omega

def order (g : Graph) (roots : List Bytes) : List Bytes := walk g [] roots

variable {g : Graph} {seen queue out roots xs : List Bytes} {x : Bytes}

private theorem run (g : Graph) (seen queue : List Bytes) :
    FIFO g seen queue (walk g seen queue) := by
  induction seen, queue using walk.induct g with
  | case1 => rw [walk]; exact .done
  | case2 _ _ _ old ih => rw [walk, if_pos old]; exact .skip old ih
  | case3 _ _ _ fresh ih => rw [walk, if_neg fresh]; exact .visit fresh ih

private theorem FIFO.output (h : FIFO g seen queue out) : walk g seen queue = out := by
  induction h with
  | done => rw [walk]
  | skip old _ ih => rw [walk, if_pos old, ih]
  | visit fresh _ ih => rw [walk, if_neg fresh, ih]

theorem order_iff : order g roots = xs ↔ Traversal g roots xs := by
  constructor
  · rintro rfl
    exact run _ _ _
  · exact FIFO.output

private theorem FIFO.distinct (h : FIFO g seen queue out) :
    out.Nodup ∧ ∀ x ∈ out, x ∉ seen := by
  induction h with
  | done => simp
  | skip _ _ ih => exact ih
  | visit fresh _ ih =>
    refine ⟨List.nodup_cons.mpr ⟨fun mem => ih.2 _ mem (by simp), ih.1⟩, ?_⟩
    intro y mem
    rcases List.mem_cons.mp mem with rfl | tail
    · exact fresh
    · exact fun old => ih.2 y tail (List.mem_cons_of_mem _ old)

theorem order_nodup (g : Graph) (roots : List Bytes) : (order g roots).Nodup :=
  (run g [] roots).distinct.1

private theorem FIFO.reachable (h : FIFO g seen queue out)
    (pending : ∀ y ∈ queue, Reachable g roots y) : ∀ y ∈ out, Reachable g roots y := by
  induction h with
  | done => simp
  | skip _ _ ih => exact ih fun y mem => pending y (List.mem_cons_of_mem _ mem)
  | visit _ _ ih =>
    have parent := pending _ (List.mem_cons_self ..)
    intro y mem
    rcases List.mem_cons.mp mem with rfl | tail
    · exact parent
    · refine ih ?_ y tail
      intro z next
      rcases List.mem_append.mp next with rest | child
      · exact pending z (List.mem_cons_of_mem _ rest)
      · exact .step parent child

/-- The final seen set covers the pending queue and the children of every
name emitted by this run. This also covers cycles back to earlier names. -/
private theorem FIFO.covers (h : FIFO g seen queue out) (x : Bytes) :
    x ∈ queue ∨ (∃ y ∈ out, x ∈ edges g y) → x ∈ seen ∨ x ∈ out := by
  induction h with
  | done => simp
  | skip old _ ih =>
    rintro (mem | child)
    · rcases List.mem_cons.mp mem with rfl | tail
      · exact .inl old
      · exact ih (.inl tail)
    · exact ih (.inr child)
  | visit _ _ ih =>
    simp only [List.mem_cons, List.mem_append] at ih ⊢
    have covered := fun h => or_left_comm.mp (or_assoc.mp (ih h))
    rintro ((rfl | tail) | ⟨y, rfl | mem, child⟩)
    · exact .inr (.inl rfl)
    · exact covered (.inl (.inl tail))
    · exact covered (.inl (.inr child))
    · exact covered (.inr ⟨y, mem, child⟩)

theorem mem_order : x ∈ order g roots ↔ Reachable g roots x := by
  have h : FIFO g [] roots (order g roots) := run _ _ _
  constructor
  · exact h.reachable (fun _ mem => .root mem) x
  · intro path
    induction path with
    | root mem => exact (h.covers _ (.inl mem)).resolve_left (by simp)
    | step _ child ih => exact (h.covers _ (.inr ⟨_, ih, child⟩)).resolve_left (by simp)

end AbiLean.NeededGraph
