/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedSession

/-!
# First different answer under replacement

Replay a complete successful command list against another set of providers.
A refusal is a result at the open itself. No call through that failed handle
is required. Only the common prefix and first different step of a replacement
matter, even if a native trace continues with recovery commands.

The two readers and the identity of the writable file key stay fixed. File
contents, exported names, versions and admitted pointer layouts may vary.
-/
namespace AbiLean.TimedContract
open GnuImage (Raw)
open TimedSession

inductive Cause where
  | version (right : Bool)
  | symbol (right : Bool)
  | word (right : Bool)
  deriving Repr, DecidableEq

inductive Verdict where
  | kept
  | loss (index : Nat) (why : Cause)
  deriving Repr, DecidableEq

def Verdict.later : Verdict → Verdict
  | .kept => .kept
  | .loss n k => .loss (n+1) k

def success : Answer → Bool
  | .opened .version | .opened .symbol => false
  | _ => true

def Good (rows : List Row) := rows.all fun row => success row.2

def scan (c : Catalog) (s : State) : List Row → Option Verdict
  | [] => some .kept
  | (a,b) :: tail => do
    let (t,z) ← step c s a
    if z = b then (scan c t tail).map Verdict.later
    else match a,z with
      | .openReader right,.opened .version => some (.loss 0 (.version right))
      | .openReader right,.opened .symbol => some (.loss 0 (.symbol right))
      | .read right,.value _ => some (.loss 0 (.word right))
      | _,_ => none

/-- Unsupported baseline commands and unsuccessful old opens are outside
the comparison. Indices count commands from zero including publications. -/
def compare (old new : Catalog) (commands : List Command) : Option Verdict := do
  let (_,answers) ← execute old start commands
  let rows := commands.zip answers
  if Good rows then scan new start rows else none

inductive Change : Command → Answer → Answer → Cause → Prop
  | version (right) :
      Change (.openReader right) (.opened .ready) (.opened .version) (.version right)
  | symbol (right) :
      Change (.openReader right) (.opened .ready) (.opened .symbol) (.symbol right)
  | word (right) {x y} (diff : x ≠ y) :
      Change (.read right) (.value x) (.value y) (.word right)

/-- The evidence is an actual replacement step following equal answers.
The suffix of the baseline still lists every requested command. -/
inductive Witness (l r : Raw) (fs : Images) : State → List Row → Nat → Cause → Prop
  | here {s a b t z k tail} (one : Step l r fs s (a,z) t) (why : Change a b z k) :
      Witness l r fs s ((a,b) :: tail) 0 k
  | later {s row t tail n k} (one : Step l r fs s row t)
      (rest : Witness l r fs t tail n k) :
      Witness l r fs s (row :: tail) (n+1) k

abbrev Summarizes (l r : Raw) (fs : Images) (c : Catalog) :=
  ∀ k, summary l r (fs k) = some (c k)

variable {l r : Raw} {fs gs : Images} {old new : Catalog}
    {s t u : State} {rows pre post tail : List Row} {a : Command}
    {b z : Answer} {n j : Nat} {k h : Cause}

/-- The witness is strictly inside the requested list. -/
theorem Witness.position (w : Witness l r gs s rows n k) :
    ∃ pre a b tail t z u, rows = pre ++ (a,b) :: tail ∧ pre.length = n ∧
      Run l r gs s pre t ∧ Step l r gs t (a,z) u ∧ Change a b z k := by
  induction w with
  | here one why => exact ⟨[],_,_,_,_,_,_,rfl,rfl,.nil _,one,why⟩
  | @later _ row _ _ _ _ one _ ih =>
    obtain ⟨p,a,b,rest,v,y,x,rfl,len,run,hit,why⟩ := ih
    exact ⟨row :: p,a,b,rest,v,y,x,rfl,by simp [len],.cons one run,hit,why⟩

/-- In particular the two continuations can differ in length or commands.
A replacement log may handle a refusal by making other calls. -/
theorem of_longer (run : Run l r gs s (pre ++ (a,z) :: post) t)
    (why : Change a b z k) :
    Witness l r gs s (pre ++ (a,b) :: tail) pre.length k := by
  induction pre generalizing s with
  | nil =>
    cases run with
    | cons one _ => exact .here one why
  | cons row pre ih =>
    cases run with
    | cons one rest => exact .later one (ih rest)

theorem Witness.found (all : Summarizes l r gs new) (w : Witness l r gs s rows n k) :
    scan new s rows = some (.loss n k) := by
  induction w with
  | here one why =>
    have hit := (step_iff all).mpr one
    cases why with
    | version | symbol => simp [scan,hit]
    | word right diff => simp [scan,hit,Ne.symm diff]
  | @later _ row _ _ _ _ one _ ih =>
    cases row
    simp [scan,(step_iff all).mpr one,ih,Verdict.later]

theorem Witness.unique (all : Summarizes l r gs new)
    (w : Witness l r gs s rows n k) (v : Witness l r gs s rows j h) :
    n = j ∧ k = h :=
  Verdict.loss.inj (Option.some.inj ((w.found all).symm.trans (v.found all)))

theorem preserved (all : Summarizes l r gs new) (run : Run l r gs s rows t) :
    scan new s rows = some .kept := by
  induction run with
  | nil => rfl
  | @cons _ _ _ row _ one _ ih =>
    cases row
    simp [scan,(step_iff all).mpr one,ih,Verdict.later]

/-- A common state admits the same command. Only an open or a word
read can break the equality. An equal answer preserves state equality. -/
theorem at_step (all : Summarizes l r gs new)
    (one : Step l r fs s (a,b) t) (good : success b = true) :
    Step l r gs s (a,b) t ∨ ∃ z u k, Step l r gs s (a,z) u ∧ Change a b z k := by
  cases one with
  | publish key => exact .inl (.publish key)
  | write ha hb => exact .inl (.write ha hb)
  | close live held => exact .inl (.close live held)
  | @acquire p right st origin free _ =>
    have bind : Bind l r (gs p.key) right s.pin.isSome
        (if right then (new p.key).b else (new p.key).a) :=
      (bind_iff (all _)).mpr rfl
    cases st with
    | version | symbol => contradiction
    | ready =>
      generalize (if right then (new p.key).b else (new p.key).a) = what at bind
      cases what with
      | ready => exact .inl (.acquire origin free bind)
      | version => exact .inr ⟨_,_,_,.acquire origin free bind,.version _⟩
      | symbol => exact .inr ⟨_,_,_,.acquire origin free bind,.symbol _⟩
  | @call p right x live held _ =>
    have value : Value l r gs s p right (read new s p right) := (value_iff all).mpr rfl
    by_cases eq : x = read new s p right
    · rw [eq]; exact .inl (.call live held value)
    · exact .inr ⟨_,_,_,.call live held value,.word _ eq⟩

theorem alternatives (all : Summarizes l r gs new)
    (run : Run l r fs s rows t) (good : Good rows = true) :
    Run l r gs s rows t ∨ ∃ n k, Witness l r gs s rows n k := by
  induction run with
  | nil => exact .inl (.nil _)
  | @cons _ _ _ row _ one _ ih =>
    rcases row with ⟨a,b⟩
    simp only [Good,List.all_cons,Bool.and_eq_true] at good
    obtain ⟨ok,more⟩ := good
    rcases at_step all one ok with same | ⟨_,_,_,hit,why⟩
    · rcases ih more with done | ⟨_,_,w⟩
      · exact .inl (.cons same done)
      · exact .inr ⟨_,_,.later same w⟩
    · exact .inr ⟨_,_,.here hit why⟩

theorem compare_eq (before : Summarizes l r fs old)
    (run : Run l r fs start rows t) (good : Good rows = true) :
    compare old new (rows.map Prod.fst) = scan new start rows := by
  simp only [compare,(execute_iff before).mpr run,bind,Option.some_bind,
    ← List.zip_of_prod (lp := rows) rfl rfl,good,if_true]


section Comparison
variable (before : Summarizes l r fs old) (after : Summarizes l r gs new)
    (run : Run l r fs start rows t) (good : Good rows = true)
include before after run good

theorem kept_iff :
    compare old new (rows.map Prod.fst) = some .kept ↔ Run l r gs start rows t := by
  rw [compare_eq before run good]
  refine ⟨fun eq => ?_,preserved after⟩
  rcases alternatives after run good with kept | ⟨_,_,w⟩
  · exact kept
  · rw [w.found after] at eq; cases eq

theorem loss_iff :
    compare old new (rows.map Prod.fst) = some (.loss n k) ↔ Witness l r gs start rows n k := by
  rw [compare_eq before run good]
  refine ⟨fun eq => ?_,Witness.found after⟩
  rcases alternatives after run good with kept | ⟨j,h,w⟩
  · rw [preserved after kept] at eq; cases eq
  · obtain ⟨rfl,rfl⟩ := Verdict.loss.inj (Option.some.inj ((w.found after).symm.trans eq))
    exact w

theorem supported : ∃ v, compare old new (rows.map Prod.fst) = some v := by
  rcases alternatives after run good with kept | ⟨_,_,w⟩
  · exact ⟨_,(kept_iff before after run good).mpr kept⟩
  · exact ⟨_,(loss_iff before after run good).mpr w⟩

theorem complete :
    (¬ ∃ u, Run l r gs start rows u) ↔
      ∃ n k, Witness l r gs start rows n k ∧
        ∀ j h, Witness l r gs start rows j h → n = j ∧ k = h := by
  constructor
  · intro no
    obtain ⟨v,eq⟩ := supported before after run good
    cases v with
    | kept => exact (no ⟨_,(kept_iff before after run good).mp eq⟩).elim
    | loss n k =>
      have w := (loss_iff before after run good).mp eq
      exact ⟨n,k,w,fun _ _ other => w.unique after other⟩
  · rintro ⟨_,_,w,_⟩ ⟨_,kept⟩
    have bad := (w.found after).symm.trans (preserved after kept)
    cases bad

theorem from_log {log : String} (cert : Certified l r gs log)
    (parsed : parse log = some (pre ++ (a,z) :: post))
    (expected : rows = pre ++ (a,b) :: tail) (why : Change a b z k) :
    compare old new (rows.map Prod.fst) = some (.loss pre.length k) := by
  obtain ⟨_,_,eq,native,_⟩ := cert
  cases Option.some.inj (parsed.symm.trans eq)
  apply (loss_iff before after run good).mpr
  rw [expected]
  exact of_longer native why

end Comparison

/-- Replace the initial contents of the writable key. Later writes still
update that key, even when the path publishes a different object. -/
def replace {α : Type} (c : Key → α) (k : Key) : Key → α :=
  fun j => if j = .old then c k else c j

theorem replace_ok (before : Summarizes l r fs old) (k : Key) :
    Summarizes l r (replace fs k) (replace old k) := by
  intro j
  by_cases h : j = .old <;> simp [replace,h,before]

/-- Captured profile summaries. The generated TimedTables certificate
independently checks these entries against the archived images. -/
def sample : Catalog
  | .old => ⟨.ready,.ready,12288,7,11⟩
  | .fresh => ⟨.ready,.ready,12288,6,27⟩
  | .peer => ⟨.ready,.symbol,12284,7,11⟩
  | .slot => ⟨.symbol,.ready,12284,7,11⟩
  | .wrong => ⟨.version,.version,12284,7,11⟩

def baseline (right : Bool) : List Command :=
  [.publish .old,.openReader right,.read right,.openReader (!right),
   .read right,.read (!right),.close right,.close (!right)]

def test (right : Bool) (key : Key) := compare sample (replace sample key) (baseline right)

/-- Reader B on the slot-deficient provider reads 7 instead of 11.
In B-first order this precedes the missing slot at the second open. -/
theorem examples (right : Bool) :
    test right .old = some .kept ∧
    test right .wrong = some (.loss 1 (.version right)) ∧
    test right .peer = some (.loss (if right then 1 else 3) (.symbol true)) ∧
    test right .slot = some (if right then .loss 2 (.word true) else .loss 1 (.symbol false)) ∧
    test right .fresh = some (.loss 2 (.word right)) := by
  cases right <;> decide +kernel

def causes : List Cause :=
  [.version false,.version true,.symbol false,.symbol true,.word false,.word true]

theorem six : causes.length = 6 ∧ causes.Nodup := by decide +kernel

theorem attained (k : Cause) : ∃ right key n, test right key = some (.loss n k) := by
  cases k with
  | version r => exact ⟨r,.wrong,1,(examples r).2.1⟩
  | symbol r =>
    cases r
    · exact ⟨false,.slot,1,(examples false).2.2.2.1⟩
    · exact ⟨true,.peer,1,(examples true).2.2.1⟩
  | word r => exact ⟨r,.fresh,2,(examples r).2.2.2.2⟩


theorem member (k : Cause) : k ∈ causes := by
  cases k <;> rename_i side <;> cases side <;> decide

def baselineRows (right : Bool) : List Row :=
  let x := if right then 11 else 7
  let y := if right then 7 else 11
  (baseline right).zip [.ack,.opened .ready,.value x,.opened .ready,
    .value x,.value y,.ack,.ack]

theorem baseline_run (before : Summarizes l r fs sample) (right : Bool) :
    Run l r fs start (baselineRows right) ⟨some .old,none,none⟩ ∧
      Good (baselineRows right) = true ∧ (baselineRows right).map Prod.fst = baseline right := by
  rw [← execute_iff before]
  cases right <;> decide +kernel

/-- All six site/cause labels are necessary already for the five
provider choices, conditional on the raw summaries of those files. -/
theorem sharp (before : Summarizes l r fs sample) (k : Cause) :
    ∃ right key n, Witness l r (replace fs key) start (baselineRows right) n k := by
  obtain ⟨right,key,n,eq⟩ := attained k
  obtain ⟨run,good,cmds⟩ := baseline_run before right
  refine ⟨right,key,n,(loss_iff before (replace_ok before key) run good).mp ?_⟩
  rw [cmds]
  exact eq

theorem necessary (before : Summarizes l r fs sample) (labels : List Cause)
    (covers : ∀ right key n k, Witness l r (replace fs key) start (baselineRows right) n k →
      k ∈ labels) : causes ⊆ labels := by
  intro k _
  obtain ⟨_,_,_,w⟩ := sharp before k
  exact covers _ _ _ _ w

end AbiLean.TimedContract
