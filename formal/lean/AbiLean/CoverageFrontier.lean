/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageContract

/-!
# The boundary of finite observation

In a finite family of complete traces, compatible prefixes of every
length imply a single matching run. A countably branching or nonclosed
semantics can have every prefix yet miss the requested infinite behavior.
-/
namespace AbiLean.CoverageContract
variable {E R F : Type} {xs ys : Behaviors E R F} {x y : Trace E R F}

theorem ext (all : ∀ n, Agree x y n) : x = y := by
  cases x with
  | finite a b =>
    exact terminal (ys := fun t => t = y) ⟨y,rfl,all _⟩
  | infinite f =>
    cases y with
    | finite a b =>
      symm
      exact terminal (ys := fun t => t = .infinite f)
        ⟨_,rfl,fun j lt => (all _ j lt).symm⟩
    | infinite g =>
      have eq : f = g := funext fun n => Token.event.inj (all (n+1) n (by omega))
      rw [eq]

private theorem avoid (ts : List (Trace E R F)) (miss : ¬ ys x) :
    ∃ n, ∀ y ∈ ts, ys y → ¬ Agree x y n := by
  induction ts with
  | nil => exact ⟨0,by simp⟩
  | cons y ts ih =>
    obtain ⟨n,none⟩ := ih
    by_cases hit : ys y
    · have separate : ∃ m, ¬ Agree x y m :=
        Classical.byContradiction fun no =>
          miss ((ext (x := x) (y := y) (fun m =>
            Classical.byContradiction fun h => no ⟨m,h⟩)).symm ▸ hit)
      obtain ⟨m,apart⟩ := separate
      refine ⟨n+m,?_⟩
      intro z mem ok pass
      rcases List.mem_cons.mp mem with rfl | inside
      · exact apart fun j lt => pass j (by omega)
      · exact none z inside ok fun j lt => pass j (by omega)
    · refine ⟨n,?_⟩
      intro z mem ok pass
      rcases List.mem_cons.mp mem with rfl | inside
      · exact hit ok
      · exact none z inside ok pass

theorem finite_closed (ts : List (Trace E R F)) (cover : ∀ y, ys y → y ∈ ts) :
    ClosedAt xs ys := by
  intro x _ all
  exact Classical.byContradiction fun miss => by
    obtain ⟨n,avoidAt⟩ := avoid ts miss
    obtain ⟨y,good,agree⟩ := all n
    exact avoidAt y (cover y good) good agree

/-- Even an infinite target family is fine for finite demanded traces. -/
theorem terminating_closed (finite : ∀ x, xs x → ∃ es r, x = .finite es r) :
    ClosedAt xs ys := by
  intro x h all
  obtain ⟨_,_,rfl⟩ := finite x h
  exact terminal (all _)

/-- Exact boundary for a single uniform depth, as opposed to a
different finite prefix for each individual missing trace. -/
def Determines (xs ys : Behaviors E R F) (depth : Nat) :=
  ∀ x, xs x → (Possible ys x depth → ys x)

theorem uniform_iff (d : Nat) :
    Determines xs ys d ↔
      ∀ x, xs x → (¬ ys x ↔ ∃ n ≤ d, ∃ k, Local ys x n k) := by
  constructor
  · intro exactAt x hx
    constructor
    · intro miss
      obtain ⟨n,k,w⟩ := finite_iff.mpr ⟨d,fun h => miss (exactAt x hx h)⟩
      exact ⟨n,Nat.le_of_not_gt fun lt => miss (exactAt x hx (w.earlier lt)),k,w⟩
    · rintro ⟨_,_,_,w⟩ hit
      exact w.missing (self hit _)
  · intro short x hx possible
    exact Classical.byContradiction fun miss => by
      obtain ⟨_,le,_,w⟩ := (short x hx).mp miss
      exact w.missing (possible.shorten le)

namespace Boundary
abbrev T := Trace Unit Unit Unit
def live : T := .infinite fun _ => ()
def finish (n : Nat) : T := .finite (List.replicate n ()) (.returned ())
def finiteRuns (x : T) := ∃ n, x = finish n

theorem agreesAt (n : Nat) : Agree live (finish n) n := by
  intro j hj
  simp [live,finish,Trace.atIndex,List.getElem?_eq_getElem (by simpa using hj :
    j < (List.replicate n ()).length)]

theorem escape : Escapes finiteRuns (fun _ => ()) := by
  refine ⟨fun n => ⟨_,⟨n,rfl⟩,agreesAt n⟩,?_⟩
  rintro ⟨n,h⟩
  cases h

theorem not_closed : ¬ ClosedAt (fun x => x = live) finiteRuns :=
  fun tight => escape.2 (tight _ rfl escape.1)

theorem no_local : ¬ ∃ n k, Local finiteRuns live n k := by
  rintro ⟨_,_,w⟩
  exact w.missing (escape.1 _)

theorem no_uniform : ClosedAt finiteRuns (fun x => x = live) ∧
    ¬ ∃ d, Determines finiteRuns (fun x => x = live) d := by
  refine ⟨finite_closed [live] (by simp),?_⟩
  rintro ⟨d,ok⟩
  have eq := ok (finish d) ⟨d,rfl⟩ ⟨live,rfl,fun j lt => (agreesAt d j lt).symm⟩
  cases eq

def onlyLive (x : T) := x = live

theorem attained (k : Kind) :
    ∃ (ys : Behaviors Unit Unit Unit) (x : T), Explains ys x k := by
  have terminalCase (r : End Unit Unit) :
      Local onlyLive (.finite [] r) 1 (classify (.terminal r : Token Unit Unit Unit)) := by
    refine .next 0 ⟨live,rfl,fun j lt => by omega⟩ ?_
    rintro ⟨_,rfl,eq⟩
    have impossible := eq 0 (by decide)
    simp [live,Trace.atIndex] at impossible
  cases k with
  | empty => exact ⟨fun _ => False,live,.localAt (.empty fun _ h => h)⟩
  | returned => exact ⟨_,_,.localAt (terminalCase (.returned ()))⟩
  | refused => exact ⟨_,_,.localAt (terminalCase (.refused ()))⟩
  | silent => exact ⟨_,_,.localAt (terminalCase .silent)⟩
  | limit => exact ⟨_,_,.limit escape⟩
  | event =>
    refine ⟨fun y => y = finish 0,live,.localAt (.next 0 ⟨_,rfl,fun j lt => by omega⟩ ?_)⟩
    rintro ⟨_,rfl,eq⟩
    have impossible := eq 0 (by decide)
    simp [live,finish,Trace.atIndex] at impossible

theorem necessary (ks : List Kind)
    (cover : ∀ (ys : Behaviors Unit Unit Unit) x, ¬ ys x → ∃ k ∈ ks, Explains ys x k) :
    catalog ⊆ ks := by
  intro k _
  obtain ⟨ys,x,h⟩ := attained k
  obtain ⟨j,inside,w⟩ := cover _ _ h.absent
  exact (h.unique w).symm ▸ inside

end Boundary
end AbiLean.CoverageContract
