/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeChange

/-!
# The next probe of one address on an infinite schedule

Require an actual probe of x eventually and equality to the expected
option byte peek s x. A recorded fault is an observation, distinct from
silence about x. Other addresses may be probed arbitrarily often. When
the initial value must itself be a legal probe, require Probeable below.

Schedules are unbounded serialized model actions. The contract ranges
over legal schedules in any specified family. It imposes no fairness,
progress or native implementation hypothesis. A finite execution that
stops is outside the infinite-schedule domain.
-/
namespace AbiLean.LifetimeStream
open LifetimeVM
open LifetimeRules (Run Step Reads run_iff)
open LifetimeChange (Cause Witness change_iff)

abbrev Schedule := Nat → Action

def take (σ : Schedule) (n : Nat) := (List.range n).map σ

def First (σ : Schedule) (x n : Nat) :=
  σ n = .read x ∧ ∀ i < n, σ i ≠ .read x

def Silent (σ : Schedule) (x : Nat) := ∀ i, σ i ≠ .read x

variable {α : Type}

def Legal (size : Sizes) (v : Atom → α) (s : State α) (σ : Schedule) :=
  ∀ n, ∃ t, Run size v s (take σ n) t

def Probeable (size : Sizes) (s : State α) (x : Nat) :=
  x < 2^64 ∧ ∀ p, s.pages (page x) = some p → InFile size p x

/-- The state is the one immediately before the first probe. -/
def At (size : Sizes) (v : Atom → α) (s : State α) (σ : Schedule)
    (x n : Nat) (before : State α) :=
  First σ x n ∧ Run size v s (take σ n) before ∧
    ∃ after, Step size v before (.read x) after

variable {size : Sizes} {v : Atom → α} {s t u : State α}
  {σ τ : Schedule} {x n m i j : Nat} {k l : Cause}

theorem take_succ (σ : Schedule) (n : Nat) :
    take σ (n+1) = take σ n ++ [σ n] := by
  simp [take,List.range_succ]

theorem probeable_iff : Probeable size s x ↔ ∃ t, Step size v s (.read x) t := by
  constructor
  · rintro ⟨addr,ok⟩
    cases hit : s.pages (page x) with
    | none => exact ⟨_,.readFault addr hit⟩
    | some p => exact ⟨_,.readByte addr hit (ok p hit)⟩
  · rintro ⟨_,one⟩
    cases one with
    | readFault addr hole => exact ⟨addr,by simp [hole]⟩
    | readByte addr hit fit =>
      refine ⟨addr,?_⟩
      intro p same
      cases Option.some.inj (same.symm.trans hit)
      exact fit

private theorem extend (old : Run size v s (take σ n) t)
    (more : Run size v s (take σ (n+1)) u) : Step size v t (σ n) u := by
  have eq := run_iff.mpr more
  rw [take_succ,append,run_iff.mpr old] at eq
  have one : Run size v t [σ n] u := run_iff.mp eq
  cases one with
  | cons first tail => cases tail; exact first

/-- The prefix definition cannot splice incompatible histories. -/
theorem legal_iff :
    Legal size v s σ ↔ ∃ states : Nat → State α, states 0 = s ∧
      ∀ n, Step size v (states n) (σ n) (states (n+1)) := by
  constructor
  · intro ok
    let states := fun n => Classical.choose (ok n)
    have runs (n : Nat) : Run size v s (take σ n) (states n) := Classical.choose_spec (ok n)
    exact ⟨states,(runs 0).unique (.nil _),fun n => extend (runs n) (runs (n+1))⟩
  · rintro ⟨states,init,next⟩ n
    refine ⟨states n,?_⟩
    induction n with
    | zero => rw [init]; exact .nil _
    | succ n ih =>
      apply run_iff.mp
      rw [take_succ,append,run_iff.mpr ih]
      exact run_iff.mpr (Run.cons (next n) (.nil _))

theorem Legal.probe (ok : Legal size v s σ) (hit : First σ x n) :
    ∃ t, At size v s σ x n t := by
  obtain ⟨t,left⟩ := ok n
  obtain ⟨u,right⟩ := ok (n+1)
  exact ⟨t,hit,left,u,hit.1 ▸ extend left right⟩

theorem First.unique (a : First σ x n) (b : First σ x m) : n = m := by
  have le : ¬ n < m := fun lt => b.2 n lt a.1
  have ge : ¬ m < n := fun lt => a.2 m lt b.1
  omega

private theorem earliest (hit : σ n = .read x) : ∃ i, First σ x i := by
  induction n using Nat.strongRecOn with
  | ind n ih =>
    by_cases earlier : ∃ i < n, σ i = .read x
    · obtain ⟨i,lt,probe⟩ := earlier
      exact ih i lt probe
    · exact ⟨n,hit,fun i lt h => earlier ⟨i,lt,h⟩⟩

theorem At.unique (p : At size v s σ x n t) (q : At size v s σ x m u) :
    n = m ∧ t = u := by
  cases p.1.unique q.1
  exact ⟨rfl,p.2.1.unique q.2.1⟩

/-- The last output of the finite prefix ending with the first read
of x. The outer option distinguishes no output from a fault. -/
def Next (size : Sizes) (v : Atom → α) (s : State α) (σ : Schedule)
    (x : Nat) (answer : Option α) :=
  ∃ n after out, First σ x n ∧ Reads size v s (take σ (n+1)) after out ∧
    out.getLast? = some answer

theorem At.next_iff {answer : Option α} (probe : At size v s σ x n t) :
    Next size v s σ x answer ↔ peek t x = answer := by
  constructor
  · rintro ⟨m,after,out,hit,r,eq⟩
    cases probe.1.unique hit
    rw [take_succ,hit.1] at r
    obtain ⟨mid,front,tail,left,right,rfl⟩ := Reads.append_iff.mp r
    cases probe.2.1.unique left.history
    cases right with
    | cons step rest =>
      cases rest
      rw [show LifetimeRules.output t (.read x) ++ [] = [peek t x] from rfl,
        List.getLast?_concat] at eq
      exact Option.some.inj eq
  · rintro rfl
    obtain ⟨front,reads⟩ := probe.2.1.reads
    obtain ⟨after,one⟩ := probe.2.2
    refine ⟨n,after,front ++ [peek t x],probe.1,?_,List.getLast?_concat _⟩
    rw [take_succ,probe.1.1]
    exact Reads.append_iff.mpr ⟨t,front,_,reads,.cons one (.nil _),rfl⟩

/-- A finite local witness is tied to the prefix before the first
probe, so changes later in the stream do not enter the comparison. -/
def Changed (size : Sizes) (v : Atom → α) (s : State α) (σ : Schedule)
    (x n i : Nat) (k : Cause) :=
  ∃ before, At size v s σ x n before ∧ Witness size v x s (take σ n) before i k

theorem Changed.unique (p : Changed size v s σ x n i k) (q : Changed size v s σ x m j l) :
    n = m ∧ i = j ∧ k = l := by
  obtain ⟨t,left,a⟩ := p
  obtain ⟨u,right,b⟩ := q
  obtain ⟨rfl,rfl⟩ := left.unique right
  exact ⟨rfl,a.unique b⟩

theorem Changed.position (p : Changed size v s σ x n i k) :
    i < n ∧ ∃ pre post before after final value,
      take σ n = pre ++ σ i :: post ∧ pre.length = i ∧
      Run size v s pre before ∧ Step size v before (σ i) after ∧
      LifetimeChange.Effect v before x (σ i) k value ∧
      LifetimeChange.Stable size v x after post final ∧
      At size v s σ x n final ∧ Next size v s σ x value ∧ value ≠ peek s x := by
  obtain ⟨final,probe,value,last,diff⟩ := p
  obtain ⟨pre,op,post,before,after,eq,len,prior,one,hit,fixed⟩ := last.position
  have length := congrArg List.length eq
  simp only [take,List.length_map,List.length_range,List.length_append,List.length_cons] at length
  have lt : i < n := by omega
  have atIndex : (take σ n)[i]? = some (σ i) := by
    rw [take,List.getElem?_map,List.getElem?_range lt]; rfl
  rw [eq,List.getElem?_append_right (Nat.le_of_eq len),len,Nat.sub_self,
    List.getElem?_cons_zero] at atIndex
  cases Option.some.inj atIndex
  exact ⟨lt,pre,post,before,after,final,value,eq,len,prior,one,hit,fixed,probe,
    probe.next_iff.mpr last.result,diff⟩

theorem loss (ok : Legal size v s σ) :
    ¬ Next size v s σ x (peek s x) ↔ Silent σ x ∨ ∃ n i k, Changed size v s σ x n i k := by
  constructor
  · intro fail
    by_cases has : ∃ n, σ n = .read x
    · obtain ⟨_,hit⟩ := has
      obtain ⟨n,first⟩ := earliest hit
      obtain ⟨before,probe⟩ := ok.probe first
      have diff : peek before x ≠ peek s x := fun eq => fail (probe.next_iff.mpr eq)
      obtain ⟨i,k,_,w,_⟩ := (change_iff probe.2.1).mp diff
      exact .inr ⟨n,i,k,before,probe,w⟩
    · exact .inl (fun i hit => has ⟨i,hit⟩)
  · rintro (quiet | ⟨_,_,_,_,probe,change⟩)
    · rintro ⟨n,_,_,hit,_⟩; exact quiet n hit.1
    · exact fun same => change.changed (probe.next_iff.mp same)

def Contract (size : Sizes) (v : Atom → α) (s : State α) (x : Nat)
    (allowed : Schedule → Prop) :=
  ∀ σ, allowed σ → Legal size v s σ → Next size v s σ x (peek s x)

theorem failure (allowed : Schedule → Prop) :
    ¬ Contract size v s x allowed ↔
      ∃ σ, allowed σ ∧ Legal size v s σ ∧
        (Silent σ x ∨ ∃ n i k, Changed size v s σ x n i k) := by
  constructor
  · intro bad
    apply Classical.byContradiction
    intro no
    apply bad
    intro σ inSet legal
    exact Classical.byContradiction fun counter =>
      no ⟨σ,inSet,legal,(loss legal).mp counter⟩
  · rintro ⟨σ,inSet,legal,cause⟩ all
    exact (loss legal).mpr cause (all σ inSet legal)

/-- The changed branch has a finite certificate. The prefix through
the probe suffices, regardless of the continuation. -/
theorem Changed.transfer (p : Changed size v s σ x n i k)
    (eq : take σ (n+1) = take τ (n+1)) : Changed size v s τ x n i k := by
  obtain ⟨before,⟨⟨hit,early⟩,steps,read⟩,w⟩ := p
  have same : ∀ j, j < n+1 → σ j = τ j := by
    simpa only [take,List.map_inj_left,List.mem_range] using eq
  have pre : take σ n = take τ n :=
    List.map_congr_left (fun j mem => same j (Nat.lt_succ_of_lt (List.mem_range.mp mem)))
  rw [pre] at steps w
  refine ⟨before,⟨⟨(same n (Nat.lt_succ_self _)).symm.trans hit,?_⟩,steps,read⟩,w⟩
  intro j lt eq'
  exact early j lt ((same _ (Nat.lt_succ_of_lt lt)).trans eq')

/-- Publication is a successful action that does not touch any page. -/
def pause : Action := .handle (.publish 0 0)
def waiting : Schedule := fun _ => pause
def delayed (x n : Nat) : Schedule := fun i => if i < n then pause else .read x

theorem waiting_silent (x : Nat) : Silent waiting x := fun _ eq => by cases eq

theorem delayed_first (x n : Nat) : First (delayed x n) x n := by
  exact ⟨by simp [delayed],fun i lt => by simp [delayed,lt,pause]⟩

theorem common (x n : Nat) : take waiting n = take (delayed x n) n := by
  apply List.map_congr_left
  exact fun _ hit => (if_pos (List.mem_range.mp hit)).symm

private theorem safe (ready : Probeable size s x) (v : Atom → α)
    (actions : ∀ i, σ i = pause ∨ σ i = .read x) (n : Nat) :
    ∃ t, Run size v s (take σ n) t ∧ Probeable size t x ∧ peek t x = peek s x := by
  induction n with
  | zero => exact ⟨s,.nil _,ready,rfl⟩
  | succ n ih =>
    obtain ⟨t,steps,can,same⟩ := ih
    have next : ∃ u, Step size v t (σ n) u ∧ Probeable size u x ∧ peek u x = peek t x := by
      rcases actions n with eq | eq <;> rw [eq]
      · exact ⟨_,.handle (.publish _ _),can,rfl⟩
      · obtain ⟨u,one⟩ := (probeable_iff (v := v)).mp can
        exact ⟨u,one,by cases one <;> exact ⟨can,rfl⟩⟩
    obtain ⟨u,one,still,eq⟩ := next
    refine ⟨u,run_iff.mp ?_,still,eq.trans same⟩
    rw [take_succ,append,run_iff.mpr steps]
    exact run_iff.mpr (Run.cons one (.nil _))

theorem waiting_legal (size : Sizes) (v : Atom → α) (s : State α) : Legal size v s waiting := by
  intro n
  induction n with
  | zero => exact ⟨s,.nil _⟩
  | succ n ih =>
    obtain ⟨t,steps⟩ := ih
    have next : ∃ u, Step size v t (waiting n) u := ⟨_,.handle (.publish 0 0)⟩
    obtain ⟨u,one⟩ := next
    refine ⟨u,run_iff.mp ?_⟩
    rw [take_succ,append,run_iff.mpr steps]
    exact run_iff.mpr (Run.cons one (.nil _))

theorem delayed_ok (ready : Probeable size s x) (v : Atom → α) (n : Nat) :
    Legal size v s (delayed x n) ∧ Next size v s (delayed x n) x (peek s x) := by
  have actions (i : Nat) : delayed x n i = pause ∨ delayed x n i = .read x := by
    unfold delayed
    split <;> simp
  have legal : Legal size v s (delayed x n) := by
    intro m
    obtain ⟨_,ok,_⟩ := safe ready v actions m
    exact ⟨_,ok⟩
  obtain ⟨t,probe⟩ := legal.probe (delayed_first x n)
  obtain ⟨u,steps,_,same⟩ := safe ready v actions n
  cases probe.2.1.unique steps
  exact ⟨legal,probe.next_iff.mpr same⟩

/-- For any proposed horizon both legal streams have identical first
n actions. The delayed stream then probes x, with exactly the expected
answer. The other stream never probes x. -/
theorem no_horizon (ready : Probeable size s x) (v : Atom → α) (n : Nat) :
    ∃ σ τ, Legal size v s σ ∧ Legal size v s τ ∧ take σ n = take τ n ∧
      Silent σ x ∧ First τ x n ∧ Next size v s τ x (peek s x) :=
  ⟨waiting,delayed x n,waiting_legal _ _ _,(delayed_ok ready v n).1,common x n,
    waiting_silent _,delayed_first _ _,(delayed_ok ready v n).2⟩

/-- This statement needs no special file assignments or initial
mappings. The delayed probe of an initial hole records a fault. -/
theorem hole (size : Sizes) (v : Atom → α) (n : Nat) :
    Legal size v (initial v) waiting ∧ Silent waiting 4096 ∧
    take waiting n = take (delayed 4096 n) n ∧
    Legal size v (initial v) (delayed 4096 n) ∧
    Next size v (initial v) (delayed 4096 n) 4096 none := by
  have ready : Probeable size (initial v) 4096 := ⟨by decide,by simp [initial]⟩
  exact ⟨waiting_legal _ _ _,waiting_silent _,common _ _,delayed_ok ready v n⟩

/-- Even allowing the prefix length to depend on the schedule cannot
give a sound and complete silence test on unrestricted legal streams.
The test may be any predicate on the finite prefix. -/
theorem no_certificate (ready : Probeable size s x) (v : Atom → α) :
    ¬ ∃ test : List Action → Prop, ∀ σ, Legal size v s σ →
      (Silent σ x ↔ ∃ n, test (take σ n)) := by
  rintro ⟨test,exactly⟩
  obtain ⟨n,accept⟩ := (exactly waiting (waiting_legal _ _ _)).mp (waiting_silent _)
  rw [common x n] at accept
  have impossible := (exactly _ (delayed_ok ready v n).1).mpr ⟨n,accept⟩
  exact impossible n (delayed_first x n).1

theorem no_loss_certificate (ready : Probeable size s x) (v : Atom → α) :
    ¬ ∃ test : List Action → Prop, ∀ σ, Legal size v s σ →
      ((¬ Next size v s σ x (peek s x)) ↔ ∃ n, test (take σ n)) := by
  rintro ⟨test,exactly⟩
  have legal := waiting_legal size v s
  obtain ⟨n,accept⟩ := (exactly waiting legal).mp
    ((loss legal).mpr (.inl (waiting_silent _)))
  rw [common x n] at accept
  obtain ⟨allowed,reads⟩ := delayed_ok ready v n
  exact (exactly _ allowed).mpr ⟨n,accept⟩ reads

/-- A deadline is additional information about a restricted family.
It need not hold in the full action language. -/
def Deadline (size : Sizes) (v : Atom → α) (s : State α) (x bound : Nat)
    (allowed : Schedule → Prop) :=
  ∀ σ, allowed σ → Legal size v s σ → ∃ j < bound, σ j = .read x

theorem bounded {allowed : Schedule → Prop} {bound : Nat}
    (deadline : Deadline size v s x bound allowed) :
    ¬ Contract size v s x allowed ↔
      ∃ σ, allowed σ ∧ Legal size v s σ ∧ ∃ n < bound, ∃ i k, Changed size v s σ x n i k := by
  rw [failure]
  constructor
  · rintro ⟨σ,inSet,ok,bad⟩
    obtain ⟨j,lt,probe⟩ := deadline σ inSet ok
    rcases bad with quiet | ⟨n,i,k,diff⟩
    · exact (quiet j probe).elim
    have first : First σ x n := by obtain ⟨_,hit,_⟩ := diff; exact hit.1
    have le : ¬ j < n := fun early => first.2 _ early probe
    exact ⟨σ,inSet,ok,n,by omega,i,k,diff⟩
  · rintro ⟨σ,inSet,ok,n,_,i,k,diff⟩
    exact ⟨σ,inSet,ok,.inr ⟨n,i,k,diff⟩⟩

end AbiLean.LifetimeStream
