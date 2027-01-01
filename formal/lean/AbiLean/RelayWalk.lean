/- SPDX-License-Identifier: Apache-2.0 -/
import Init

/-!
# Finite functional graphs with tail transfers

Each node either transfers control to another node or produces a value.
The partial step function leaves unsupported instructions undefined.
Finite and infinite executions below do not mention a node list, fuel,
or the walker's visited-state check.
-/
namespace AbiLean.RelayWalk

inductive Edge (α β : Type) where
  | next (dest : α)
  | stop (value : β)
  deriving Repr, DecidableEq

inductive Verdict (β : Type) where
  | done (value : β)
  | diverges
  deriving Repr, DecidableEq

variable {α β : Type}

inductive Reach (step : α → Option (Edge α β)) : α → α → Prop where
  | refl {x} : Reach step x x
  | next {x y z} (edge : step x = some (.next y)) (rest : Reach step y z) : Reach step x z

inductive Terminates (step : α → Option (Edge α β)) : α → β → Prop where
  | stop {x b} (edge : step x = some (.stop b)) : Terminates step x b
  | next {x y b} (edge : step x = some (.next y)) (rest : Terminates step y b) :
      Terminates step x b

def Infinite (step : α → Option (Edge α β)) (x : α) : Prop :=
  ∃ f : Nat → α, f 0 = x ∧ ∀ n, step (f n) = some (.next (f (n+1)))

/-- A finite prefix reaches a nonempty path back to its own source. -/
def Cyclic (step : α → Option (Edge α β)) (x : α) : Prop :=
  ∃ y z, Reach step x y ∧ step y = some (.next z) ∧ Reach step z y

def InScope (nodes : List α) (step : α → Option (Edge α β)) (x : α) : Prop :=
  ∀ y, Reach step x y → y ∈ nodes

variable [DecidableEq α]

private def search (nodes : List α) (step : α → Option (Edge α β)) :
    Nat → List α → α → Option (Verdict β)
  | 0, _, _ => none
  | fuel+1, left, x =>
    if x ∈ left then
      match step x with
      | some (.next y) => search nodes step fuel (left.erase x) y
      | some (.stop b) => some (.done b)
      | none => none
    else if x ∈ nodes then some .diverges else none

/-- Consume one occurrence on each transfer. Duplicates may delay cycle
detection. An unknown source or undefined step reports no verdict. -/
def walk (nodes : List α) (step : α → Option (Edge α β)) (start : α) : Option (Verdict β) :=
  search nodes step (nodes.length+1) nodes start

variable {nodes left : List α} {step : α → Option (Edge α β)}
  {x y z : α} {b : β} {v : Verdict β}

section Semantics
omit [DecidableEq α]

theorem Reach.snoc (path : Reach step x y) (edge : step y = some (.next z)) :
    Reach step x z := by
  induction path with
  | refl => exact .next edge .refl
  | next e _ ih => exact .next e (ih edge)

private theorem Cyclic.progress (cy : Cyclic step x) :
    ∃ y, step x = some (.next y) ∧ Cyclic step y := by
  obtain ⟨u,w,p,e,back⟩ := cy
  cases p with
  | refl => exact ⟨w,e,_,w,back,e,back⟩
  | next a rest => exact ⟨_,a,_,_,rest,e,back⟩

theorem Cyclic.infinite (cy : Cyclic step x) : Infinite step x := by
  let move := fun u => match step u with
    | some (.next w) => w
    | _ => u
  let f : Nat → α := fun n => Nat.rec (motive := fun _ => α) x (fun _ u => move u) n
  have active (n : Nat) : Cyclic step (f n) := by
    induction n with
    | zero => exact cy
    | succ n ih =>
      obtain ⟨w,e,c⟩ := ih.progress
      change Cyclic step (move (f n))
      simpa [move,e] using c
  refine ⟨f,rfl,fun n => ?_⟩
  obtain ⟨w,e,_⟩ := (active n).progress
  change step (f n) = some (.next (move (f n)))
  simp [move,e]

theorem Infinite.tail (run : Infinite step x) (edge : step x = some (.next y)) :
    Infinite step y := by
  obtain ⟨f,rfl,h⟩ := run
  have same := (h 0).symm.trans edge
  exact ⟨fun n => f (n+1),Edge.next.inj (Option.some.inj same),fun n => h (n+1)⟩

theorem Terminates.not_infinite (done : Terminates step x b) : ¬ Infinite step x := by
  induction done with
  | stop edge =>
    rintro ⟨f,rfl,h⟩
    cases Option.some.inj ((h 0).symm.trans edge)
  | next e _ ih => exact fun run => ih (run.tail e)

theorem Terminates.unique {c : β} (a : Terminates step x b) (other : Terminates step x c) :
    b = c := by
  induction a with
  | stop e =>
    cases other with
    | stop h => exact Edge.stop.inj (Option.some.inj (e.symm.trans h))
    | next h _ => cases Option.some.inj (e.symm.trans h)
  | next e _ ih =>
    cases other with
    | stop h => cases Option.some.inj (e.symm.trans h)
    | next h rest =>
      cases Edge.next.inj (Option.some.inj (e.symm.trans h))
      exact ih rest

/-- Only reachable sources have to be supported. -/
def Defined (step : α → Option (Edge α β)) (x : α) : Prop :=
  ∀ y, Reach step x y → ∃ edge, step y = some edge

theorem Terminates.defined (done : Terminates step x b) : Defined step x := by
  induction done with
  | stop e =>
    intro y path
    cases path with
    | refl => exact ⟨_,e⟩
    | next h _ => cases Option.some.inj (e.symm.trans h)
  | next e _ ih =>
    intro y path
    cases path with
    | refl => exact ⟨_,e⟩
    | next h rest =>
      cases Edge.next.inj (Option.some.inj (e.symm.trans h))
      exact ih y rest

theorem Infinite.defined (run : Infinite step x) : Defined step x := by
  intro y path
  induction path with
  | refl =>
    obtain ⟨f,rfl,h⟩ := run
    exact ⟨_,h 0⟩
  | next e _ ih => exact ih (run.tail e)

private def Reports (step : α → Option (Edge α β)) (x : α) : Verdict β → Prop
  | .done b => Terminates step x b
  | .diverges => Cyclic step x

private theorem Reports.prepend (edge : step x = some (.next y)) (h : Reports step y v) :
    Reports step x v := by
  cases v with
  | done b => exact Terminates.next edge h
  | diverges =>
    obtain ⟨u,w,p,e,back⟩ := h
    exact ⟨u,w,.next edge p,e,back⟩

end Semantics

/-- Every consumed node has a nonempty path to the current state. This
makes a repeated node a positive witness of a cycle, even for a self-loop.
The proof works for any transition function agreeing on the supplied list. -/
private theorem search_sound {fuel : Nat} {rel : α → Option (Edge α β)}
    (agree : ∀ u ∈ nodes, step u = rel u) (sub : left ⊆ nodes)
    (past : ∀ u ∈ nodes, u ∉ left → ∃ w, rel u = some (.next w) ∧ Reach rel w x)
    (ok : search nodes step fuel left x = some v) : Reports rel x v := by
  induction fuel generalizing left x with
  | zero => cases ok
  | succ fuel ih =>
    rw [search] at ok
    split at ok
    · rename_i fresh
      rw [agree x (sub fresh)] at ok
      cases e : rel x with
      | none => simp [e] at ok
      | some a =>
        cases a with
        | stop b =>
          simp [e] at ok
          subst v
          exact Terminates.stop e
        | next y =>
          simp [e] at ok
          refine Reports.prepend e (ih (fun {_} m => sub (List.mem_of_mem_erase m)) ?_ ok)
          intro u mem used
          by_cases same : u = x
          · subst u; exact ⟨y,e,.refl⟩
          obtain ⟨w,h,p⟩ := past u mem (fun m => used ((List.mem_erase_of_ne same).mpr m))
          exact ⟨w,h,p.snoc e⟩
    · rename_i used
      split at ok
      · rename_i mem
        cases ok
        obtain ⟨w,h,p⟩ := past x mem used
        exact ⟨x,w,.refl,h,p⟩
      · cases ok

private theorem sound {rel : α → Option (Edge α β)}
    (ok : walk nodes step x = some v) (agree : ∀ u ∈ nodes, step u = rel u) :
    Reports rel x v :=
  search_sound agree (List.Subset.refl nodes) (fun _ m notMem => False.elim (notMem m)) ok

theorem done_sound (ok : walk nodes step x = some (.done b)) : Terminates step x b :=
  sound ok (fun _ _ => rfl)

theorem cycle_of_diverges (ok : walk nodes step x = some .diverges) : Cyclic step x :=
  sound ok (fun _ _ => rfl)

theorem diverges_sound (ok : walk nodes step x = some .diverges) : Infinite step x :=
  (cycle_of_diverges ok).infinite

private theorem search_total {fuel : Nat} (budget : left.length < fuel)
    (scope : InScope nodes step x) (valid : Defined step x) :
    ∃ r, search nodes step fuel left x = some r := by
  induction fuel generalizing left x with
  | zero => omega
  | succ fuel ih =>
    rw [search]
    by_cases fresh : x ∈ left
    · obtain ⟨a,e⟩ := valid x .refl
      cases a with
      | stop b => exact ⟨.done b, by simp [fresh,e]⟩
      | next y =>
        have size : (left.erase x).length < fuel := by
          rw [List.length_erase_of_mem fresh]
          have : left ≠ [] := by rintro rfl; cases fresh
          have := List.length_pos.mpr this
          omega
        simpa [fresh,e] using ih (x := y) size (fun _ p => scope _ (.next e p))
          (fun _ p => valid _ (.next e p))
    · exact ⟨.diverges,by simp [fresh,scope x .refl]⟩

private theorem scope_of_walk (ok : walk nodes step x = some v) : InScope nodes step x := by
  let rel := fun u => if u ∈ nodes then step u else none
  have res := sound (rel := rel) ok (fun _ m => (if_pos m).symm)
  have valid : Defined rel x := by
    cases v with
    | done _ => exact Terminates.defined res
    | diverges => exact (Cyclic.infinite res).defined
  clear ok res
  have inside {u : α} (h : Defined rel u) : u ∈ nodes := by
    obtain ⟨_,eq⟩ := h u .refl
    by_cases mem : u ∈ nodes
    · exact mem
    · simp [rel,mem] at eq
  intro u p
  induction p with
  | refl => exact inside valid
  | next e _ ih =>
    have h : rel _ = _ := (if_pos (inside valid)).trans e
    exact ih (fun _ path => valid _ (.next h path))

/-- Missing definitions and omitted sources are the only reasons for an
unsupported walk. Neither running out of fuel nor a cycle can cause it. -/
theorem domain_iff : (∃ r, walk nodes step x = some r) ↔ InScope nodes step x ∧ Defined step x := by
  constructor
  · rintro ⟨r,ok⟩
    refine ⟨scope_of_walk ok,?_⟩
    cases r with
    | done _ => exact (done_sound ok).defined
    | diverges => exact (diverges_sound ok).defined
  · rintro ⟨scope,valid⟩
    exact search_total (Nat.lt_succ_self nodes.length) scope valid

theorem done_iff (scope : InScope nodes step x) :
    walk nodes step x = some (.done b) ↔ Terminates step x b := by
  refine ⟨done_sound,fun done => ?_⟩
  obtain ⟨v,ok⟩ := domain_iff.mpr ⟨scope,done.defined⟩
  cases v with
  | done c => rw [done.unique (done_sound ok)]; exact ok
  | diverges => exact False.elim (done.not_infinite (diverges_sound ok))

theorem diverges_iff (scope : InScope nodes step x) :
    walk nodes step x = some .diverges ↔ Infinite step x := by
  refine ⟨diverges_sound,fun run => ?_⟩
  obtain ⟨v,ok⟩ := domain_iff.mpr ⟨scope,run.defined⟩
  cases v with
  | done c => exact False.elim ((done_sound ok).not_infinite run)
  | diverges => exact ok

theorem infinite_iff_cycle (scope : InScope nodes step x) :
    Infinite step x ↔ Cyclic step x :=
  ⟨fun run => cycle_of_diverges ((diverges_iff scope).mpr run),Cyclic.infinite⟩

omit [DecidableEq α] in
theorem defined_scope (covered : ∀ u e, step u = some e → u ∈ nodes) (valid : Defined step x) :
    InScope nodes step x := by
  intro u p
  obtain ⟨e,h⟩ := valid u p
  exact covered u e h

theorem total (start_mem : x ∈ nodes) (defined : ∀ u ∈ nodes, ∃ e, step u = some e)
    (closed : ∀ u ∈ nodes, ∀ w, step u = some (.next w) → w ∈ nodes) :
    ∃ r, walk nodes step x = some r := by
  have scope : InScope nodes step x := by
    intro u path
    induction path with
    | refl => exact start_mem
    | next e _ ih => exact ih (closed _ start_mem _ e)
  exact domain_iff.mpr ⟨scope,fun u p => defined u (scope u p)⟩

private def chain (endEdge : Edge Nat Nat) (n : Nat) : Option (Edge Nat Nat) :=
  if n < 4 then some (.next (n+1)) else if n = 4 then some endEdge else none

example : walk [0,1,2,3,4] (chain (.stop 7)) 0 = some (.done 7) := by decide +kernel
example : walk [0,1,2,3,4] (chain (.next 2)) 0 = some .diverges := by decide +kernel
example : walk [0,1,2,3] (chain (.stop 7)) 0 = none := by decide +kernel
example : walk [0,1,2,3,4,5] (chain (.next 5)) 0 = none := by decide +kernel

end AbiLean.RelayWalk
