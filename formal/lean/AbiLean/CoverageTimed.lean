/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageTransfer
import AbiLean.TimedClient
import AbiLean.TimedTransfer

/-!
# The generic observation contract instantiated on timed ELF families

A trace here is an answered, successful request history. Binary
availability forgets numeric return values, while frozen behavior keeps
them. A refusal can remove an old history. Recoveries from previously
failed opens impose no obligations. Neither view is a source API.
-/
namespace AbiLean.CoverageTimed
open CoverageContract CoverageTransfer TimedSession
open GnuImage (Raw)
open TimedContract (Good Summarizes)
open TimedLookup (Admitted)

abbrev Families := Side → Images
abbrev Tables := Side → Catalog
abbrev Behavior := Behaviors Row Unit Unit

def domain (l r : Raw) (x : Families) :=
  ∀ d k, (x d k).size = 13088 ∧ ∃ i, Admitted l r (x d k) i

def extract (l r : Raw) (x : Families) (y : Tables) :=
  ∀ d, Summarizes l r (x d) (y d)

def mask (row : Row) : Row := match row with
  | (.read r,_) => (.read r,.value 0)
  | pair => pair

def visible (a : Axis) (rows : List Row) :=
  if a = .binary then rows.map mask else rows

def observe (allowed : List Row → Prop) (a : Axis) : Behavior := fun t =>
  (a = .binary ∨ a = .frozenBehavior) ∧
    ∃ rows, Good rows = true ∧ allowed rows ∧ t = .finite (visible a rows) (.returned ())

def raw (l r : Raw) : Semantics Families Row Unit Unit :=
  fun x a d => observe (fun rows => ∃ s, Run l r (x d) start rows s) a

def model : Semantics Tables Row Unit Unit := fun y a d =>
  observe (fun rows => ∃ s,
    execute (y d) start (rows.map Prod.fst) = some (s,rows.map Prod.snd)) a

def demand (ch : Axis) : Policy Families := fun _ a d => a = ch ∧ d = .preserve

variable {l r : Raw} {x : Families} {y : Tables}

theorem input_iff : domain l r x ↔ ∃ y, extract l r x y := by
  constructor
  · intro h
    have existsInfo (d : Side) (k : Key) :
        ∃ v, summary l r (x d k) = some v := by
      obtain ⟨size,i,ok⟩ := h d k
      exact ⟨_,summary_iff.mpr ⟨size,i,ok,rfl⟩⟩
    exact ⟨fun d k => Classical.choose (existsInfo d k),
      fun d k => Classical.choose_spec (existsInfo d k)⟩
  · rintro ⟨y,h⟩ d k
    obtain ⟨size,i,ok,_⟩ := summary_iff.mp (h d k)
    exact ⟨size,i,ok⟩

theorem translated (l r : Raw) :
    Translation (domain l r) (raw l r) (extract l r) model := by
  apply domain_iff.mpr
  intro x admitted
  refine ⟨input_iff.mp admitted,?_⟩
  intro y family a d t
  simp only [raw,model,observe,execute_iff (family d)]

theorem active (l r : Raw) (a : Axis) (x : Families) :
    Compatible (raw l r) (demand a) x ↔
      CoverageContract.Includes (raw l r x a .old) (raw l r x a .replacement) := by
  constructor
  · exact fun h => h a .preserve ⟨rfl,rfl⟩
  · rintro h _ _ ⟨rfl,rfl⟩
    exact h

theorem frozen :
    Compatible (raw l r) (demand .frozenBehavior) x ↔
    TimedSuite.Preserves l r (x .old) (x .replacement) := by
  rw [active]
  constructor
  · intro pass rows s old good
    have seen : raw l r x .frozenBehavior .old (.finite rows (.returned ())) :=
      ⟨.inr rfl,rows,good,⟨s,old⟩,rfl⟩
    obtain ⟨_,ys,_,history,eq⟩ := pass _ seen
    cases Trace.finite.inj eq |>.1
    exact history
  · rintro keep _ ⟨a,rows,good,⟨s,old⟩,result⟩
    exact ⟨a,rows,good,keep rows s old good,result⟩

theorem weakens (h : Compatible (raw l r) (demand .frozenBehavior) x) :
    Compatible (raw l r) (demand .binary) x := by
  rw [active]
  rintro t ⟨a,rows,good,⟨s,old⟩,result⟩
  exact ⟨a,rows,good,frozen.mp h rows s old good,result⟩

theorem complete (admitted : domain l r x) (family : extract l r x y) (a : Axis) :
    (¬ Compatible (raw l r) (demand a) x) ↔
    ∃ t n k, LocalWitness model (demand a) x y a .preserve t n k := by
  have closed : ClosedAt (raw l r x a .old) (raw l r x a .replacement) := by
    apply terminating_closed
    rintro _ ⟨_,_,_,_,eq⟩
    exact ⟨_,_,eq⟩
  have iff := (local_transfer (translated l r) admitted family (demand a) a .preserve
    ⟨rfl,rfl⟩).mp closed
  rw [active,loss_iff]
  constructor
  · rintro ⟨t,ok,_,_,w⟩
    exact ⟨t,(iff t ok).mp w.absent⟩
  · rintro ⟨t,n,k,w⟩
    have old := (translated l r).backward _ admitted _ family a .old t w.2.1
    exact ⟨t,old,classify_iff.mp ((iff t old).mpr ⟨n,k,w⟩)⟩

theorem suite (family : extract l r x y) :
    Compatible (raw l r) (demand .frozenBehavior) x ↔
      TimedSuite.all (y .old) (y .replacement) = true :=
  frozen.trans (TimedSuite.complete_iff (family .old) (family .replacement)).symm

theorem adaptive (family : extract l r x y) :
    Compatible (raw l r) (demand .frozenBehavior) x ↔
      TimedClient.Includes l r (x .old) (x .replacement) :=
  (suite family).trans (TimedClient.exact_iff (family .old) (family .replacement))

end AbiLean.CoverageTimed
