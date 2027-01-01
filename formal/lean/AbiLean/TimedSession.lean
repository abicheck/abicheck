/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedState

/-!
# A relational specification for opens, releases and calls

The dynamic group holds a common provider while either reader remains
open. A failed open commits no new handle. All biases quantify over
algebraic relocation effects. Actual placement and permission checks
are separate. TimedTransfer relates the value rule below to the two
pointer loads in private memory.
-/
namespace AbiLean.TimedSession
open GnuImage (Raw)
open TimedLookup (Status Admitted Ordered canonical)
abbrev Images := Key → Raw

/-- A new acquisition consults the path. A hit uses the exact
existing lease even if publication has changed since the first open. -/
inductive Source (s : State) : Lease → Prop
  | kept {p} (same : s.pin = some p) : Source s p
  | new {k} (cold : s.pin = none) (hit : s.path = some k) :
      Source s ⟨k,s.old,false,false⟩

def Bind (l r o : Raw) (right loaded : Bool) (st : Status) :=
  ∃ i, Admitted l r o i ∧ ∀ rb ob,
    Ordered i right loaded rb ob st (canonical st right loaded rb ob i.d.q)

def backing (o : Raw) (key : Key) (old : Option Pair) : Pair :=
  match key, old with
  | .old, some ab => ab
  | _, _ => (word o 8188, word o 8192)

inductive Value (l r : Raw) (fs : Images) (s : State) (p : Lease) (right : Bool) :
    Nat → Prop
  | frozen {i} (file : Admitted l r (fs p.key) i)
      (lower : right = false ∨ i.d.q = 12284) :
      Value l r fs s p right (backing (fs p.key) p.key p.atOpen).1
  | clean {i} (file : Admitted l r (fs p.key) i) (upper : right = true)
      (second : i.d.q = 12288) :
      Value l r fs s p right (backing (fs p.key) p.key s.old).2

inductive Step (l r : Raw) (fs : Images) (s : State) : Row → State → Prop
  | publish (k : Key) : Step l r fs s (.publish k,.ack) {s with path := some k}
  | write {a b} (ha : a < 2^32) (hb : b < 2^32) :
      Step l r fs s (.write a b,.ack) {s with old := some (a,b)}
  | acquire {p right st} (origin : Source s p) (free : p.has right = false)
      (bind : Bind l r (fs p.key) right s.pin.isSome st) :
      Step l r fs s (.openReader right,.opened st) (bindResult s p right st)
  | close {p right} (live : s.pin = some p) (held : p.has right = true) :
      Step l r fs s (.close right,.ack) (release s p right)
  | call {p right x} (live : s.pin = some p) (held : p.has right = true)
      (result : Value l r fs s p right x) :
      Step l r fs s (.read right,.value x) s

inductive Run (l r : Raw) (fs : Images) : State → List Row → State → Prop
  | nil (s) : Run l r fs s [] s
  | cons {s t u a xs} (one : Step l r fs s a t) (tail : Run l r fs t xs u) :
      Run l r fs s (a :: xs) u

def Certified (l r : Raw) (images : Images) (log : String) :=
  ∃ rows s, parse log = some rows ∧ Run l r images start rows s ∧ s.pin = none

variable {l r o : Raw} {images : Images} {catalog : Catalog} {log : String}
  {s t : State} {p : Lease} {right loaded : Bool} {st : Status} {a : Command}
  {b : Answer} {v : Info} {x : Nat} {rows : List Row}

theorem source_iff : select s = some p ↔ Source s p := by
  constructor
  · rw [select]
    cases pin : s.pin with
    | some q => intro eq; cases eq; exact .kept pin
    | none =>
      intro eq
      obtain ⟨k,hit,rfl⟩ := Option.map_eq_some.mp eq
      exact .new pin hit
  · intro src
    cases src with
    | kept h => simp [select,h]
    | new cold hit => simp [select,cold,hit]

theorem bind_iff (ok : summary l r o = some v) :
    Bind l r o right loaded st ↔ (if right then v.b else v.a) = st := by
  obtain ⟨_,i,good,rfl⟩ := summary_iff.mp ok
  have both : (if right then (info i o).b else (info i o).a) = TimedLookup.lookup i right := by
    cases right <;> rfl
  rw [both]
  constructor
  · rintro ⟨j,adm,effects⟩
    cases good.unique adm
    exact ((TimedLookup.ordered_iff good).mp (effects 0 0)).1
  · rintro rfl
    exact ⟨i,good,fun rb ob => (TimedLookup.ordered_iff good).mpr
      ⟨rfl,TimedLookup.effects_eq good _ _ rb ob⟩⟩

theorem payload (all : ∀ k, summary l r (images k) = some (catalog k)) (k : Key)
    (old : Option Pair) : current catalog k old = backing (images k) k old := by
  obtain ⟨_,i,_,eq⟩ := summary_iff.mp (all k)
  rw [current,← eq]
  cases k <;> cases old <;> rfl

theorem value_iff (all : ∀ k, summary l r (images k) = some (catalog k)) :
    Value l r images s p right x ↔ read catalog s p right = x := by
  obtain ⟨_,i,good,eq⟩ := summary_iff.mp (all p.key)
  rw [read,payload all,payload all,← eq]
  simp only [info,Bool.and_eq_true,beq_iff_eq]
  constructor
  · intro value
    cases value with
    | frozen file lower =>
      cases good.unique file
      rw [if_neg (by rcases lower with h|h <;> simp [h])]
    | clean file upper second =>
      cases good.unique file
      rw [if_pos ⟨upper,second⟩]
  · rintro rfl
    split
    · next h => exact .clean good h.1 h.2
    · next h =>
      apply Value.frozen good
      have q := good.addends.2
      cases right with
      | false => exact .inl rfl
      | true => exact .inr (q.resolve_right (fun yes => h ⟨rfl,yes⟩))

theorem step_iff (all : ∀ k, summary l r (images k) = some (catalog k)) :
    step catalog s a = some (t,b) ↔ Step l r images s (a,b) t := by
  constructor
  · intro pass
    cases a with
    | publish k => cases pass; exact .publish k
    | write a b =>
      obtain ⟨⟨ha,hb⟩,eq⟩ := Option.ite_none_right_eq_some.mp pass
      cases eq; exact .write ha hb
    | openReader right =>
      obtain ⟨p,src,pass⟩ := Option.bind_eq_some.mp pass
      cases status : p.has right with
      | true => simp [status] at pass
      | false =>
        simp only [status,Bool.false_eq_true,if_false] at pass
        cases pass
        exact .acquire (source_iff.mp src) status ((bind_iff (all _)).mpr rfl)
    | read right =>
      obtain ⟨p,live,pass⟩ := Option.bind_eq_some.mp pass
      obtain ⟨held,eq⟩ := Option.ite_none_right_eq_some.mp pass
      cases eq; exact .call live held ((value_iff all).mpr rfl)
    | close right =>
      obtain ⟨p,live,pass⟩ := Option.bind_eq_some.mp pass
      obtain ⟨held,eq⟩ := Option.ite_none_right_eq_some.mp pass
      cases eq; exact .close live held
  · intro one
    cases one with
    | publish => rfl
    | write ha hb => simp [step,ha,hb]
    | acquire src free bind =>
      cases (bind_iff (all _)).mp bind
      simp [step,source_iff.mpr src,free]
    | call live held value => simp [step,live,held,(value_iff all).mp value]
    | close live held => simp [step,live,held]

theorem execute_iff (all : ∀ k, summary l r (images k) = some (catalog k)) :
    execute catalog s (rows.map Prod.fst) = some (t,rows.map Prod.snd) ↔
      Run l r images s rows t := by
  induction rows generalizing s with
  | nil =>
    constructor
    · intro ok; cases ok; exact .nil _
    · intro run; cases run; rfl
  | cons head xs ih =>
    rcases head with ⟨cmd,ans⟩
    constructor
    · intro pass
      obtain ⟨⟨mid,b⟩,one,rest⟩ := Option.bind_eq_some.mp pass
      obtain ⟨⟨last,out⟩,done,eq⟩ := Option.bind_eq_some.mp rest
      cases eq
      exact .cons ((step_iff all).mp one) (ih.mp done)
    · intro run
      cases run with
      | cons one tail =>
        simp [execute,(step_iff all).mpr one,ih.mpr tail]

theorem raw_iff (all : ∀ k, summary l r (images k) = some (catalog k)) :
    accept catalog log = true ↔ Certified l r images log := by
  unfold accept
  cases parsed : parse log with
  | none => simp [Certified,parsed]
  | some rows =>
    constructor
    · cases eq : execute catalog start (rows.map Prod.fst) with
      | none => simp [eq]
      | some p =>
        obtain ⟨s,ans⟩ := p
        simp only [eq,Bool.and_eq_true,Option.isNone_iff_eq_none,decide_eq_true_eq]
        rintro ⟨pin,rfl⟩
        exact ⟨_,_,parsed,(execute_iff all).mp eq,pin⟩
    · rintro ⟨xs,s,h,r,closed⟩
      cases Option.some.inj (parsed.symm.trans h)
      simp [(execute_iff all).mpr r,closed]

end AbiLean.TimedSession
