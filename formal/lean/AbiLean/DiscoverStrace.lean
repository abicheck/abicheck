/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealNames

/-!
# From strace lines to the ordered discovery stream

The acquisition layer supplies one complete string, in the format of
the pinned x86-64 strace filter. Writev payloads are abbreviated. The
return count is authoritative for aligning the separate stderr bytes.
All ordinary file operations pass through verbatim for exact comparison
by the discovery model. A cache mapping retains a positional marker.
-/
namespace AbiLean.DiscoverStrace
open OwnerPlacement (Bases)
open AliasModel (Event)

abbrev Item := Sum SealOffsets.Op (Option String)

private def digit (c : Char) : Option Nat :=
  if '0' ≤ c ∧ c ≤ '9' then some (c.toNat - 48)
  else if 'a' ≤ c ∧ c ≤ 'f' then some (c.toNat - 87)
  else none

def hex (s : String) : Option Nat := do
  if s.startsWith "0x" ∧ 3 ≤ s.length ∧ s.length ≤ 18 then
    (s.drop 2).toList.foldlM (fun a c => do return a*16 + (← digit c)) 0
  else none

private def natural (s : String) : Option Nat := do
  let n ← s.toNat?
  if n < 2^64 ∧ s = toString n then some n else none

/-- The ordinary syscall result column is padded on the left. -/
private def columns (s : String) : Option (String × String) := do
  let [call,result] := s.splitOn " = " | none
  let args := call.trimRight
  if args.endsWith ")" then some (args.dropRight 1,result) else none

inductive Token where
  | diagnostic (n : Nat)
  | protect (addr len : Nat)
  | cache (addr len : Nat)
  | anonymous (addr : Nat)
  | exit (n : Nat)
  | group (n : Nat)
  | literal
  deriving Repr, DecidableEq

def anon := "mmap(NULL, 8192, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0) = "

/-- Lexical rules for the observed abbreviation format. There may be
multiple writes per line of diagnostics and multiple lines per write. -/
def lex (s : String) : Option Token := do
  if s.startsWith anon then return .anonymous (← hex (s.drop anon.length))
  if s.isEmpty || s.contains '\r' then none
  else if s.startsWith "writev(" then
    let (args,res) ← columns s
    let [data,vecs] := args.splitOn "], " | none
    let count ← natural vecs
    if data.startsWith "writev(2, [{iov_base=" && (data.endsWith "}" || data.endsWith "}, ...") &&
        0 < count && count ≤ 1024 then return .diagnostic (← natural res)
    else none
  else if s.startsWith "mprotect(" then
    let (args,res) ← columns s
    let [addr,len,mode] := args.splitOn ", " | none
    if mode == "PROT_READ" && res == "0" then
      return .protect (← hex (addr.drop "mprotect(".length)) (← natural len)
    else none
  else if s.startsWith "exit(" || s.startsWith "exit_group(" then
    let (args,res) ← columns s
    if res != "?" then none
    else if s.startsWith "exit(" then return .exit (← natural (args.drop "exit(".length))
    else return .group (← natural (args.drop "exit_group(".length))
  else if s.startsWith "mmap(NULL, " then
    let (args,res) ← columns s
    match args.splitOn ", " with
    | ["mmap(NULL",len,"PROT_READ","MAP_PRIVATE","3","0"] =>
      return .cache (← hex res) (← natural len)
    | _ => return .literal
  else return .literal

def rounded (n : Nat) := (n+4095) / 4096 * 4096

inductive Action where
  | emit (item : Item)
  | skip
  | stop
  deriving Repr, DecidableEq

private def action (b : Bases) (ev : Event) (s : String) : Token → Option Action
  | .diagnostic n => if 0 < n then some (.emit (.inl (.inl n))) else none
  | .protect a n => if 0 < n then some (.emit (.inl (.inr (a,n)))) else none
  | .cache a n =>
    if 0 < n ∧ SealReceipt.outside b a (rounded n) then some (.emit (.inr none)) else none
  | .anonymous a => if SealReceipt.outside b a 8192 then some .skip else none
  | .exit n => match ev with
    | .returned _ _ e => if n % 256 = e then some .stop else none
    | _ => none
  | .group n => match ev with
    | .version => if n = 1 then some .stop else none
    | .dependency | .missingPeer | .missingSlot => if n = 127 then some .stop else none
    | _ => none
  | .literal => some (.emit (.inr (some s)))

def line (b : Bases) (ev : Event) (s : String) : Option Action :=
  (lex s).bind (action b ev s)

def lines (b : Bases) (ev : Event) : List String → Option (List Item)
  | [] => none
  | s :: ss => do
    match ← line b ev s with
    | .stop => if ss = [""] then some [] else none
    | .skip => lines b ev ss
    | .emit item => return item :: (← lines b ev ss)

def parse (b : Bases) (ev : Event) (raw : String) : Option (List Item) :=
  lines b ev (raw.splitOn "\n")

/-- A complete anonymous allocation or page-rounded cache mapping must
be disjoint from every reserved object region. -/
def Exterior (b : Bases) (a n : Nat) :=
  (a % 4096 = 0 ∧ n % 4096 = 0 ∧ 0 < n ∧ a+n ≤ 2^64) ∧
  ∀ site, DataMemory.Apart a n (LiveSpace.base b site + LiveSpace.lo site)
    (LiveSpace.hi site - LiveSpace.lo site)

/-- Declarative relation on lexical tokens. Only one token can be
erased. The cache loses its address after validation, but keeps its place. -/
def Valid (b : Bases) (ev : Event) (s : String) : Token → Action → Prop
  | .diagnostic n,out => 0 < n ∧ out = .emit (.inl (.inl n))
  | .protect a n,out => 0 < n ∧ out = .emit (.inl (.inr (a,n)))
  | .cache a n,out => 0 < n ∧ Exterior b a (rounded n) ∧ out = .emit (.inr none)
  | .anonymous a,out => Exterior b a 8192 ∧ out = .skip
  | .literal,out => out = .emit (.inr (some s))
  | .exit n,out => (∃ x y, ev = .returned x y (n % 256)) ∧ out = .stop
  | .group n,out =>
    ((ev = .version ∧ n = 1) ∨
      ((ev = .dependency ∨ ev = .missingPeer ∨ ev = .missingSlot) ∧ n = 127)) ∧ out = .stop

def Record (b : Bases) (ev : Event) (s : String) (out : Action) :=
  ∃ t, lex s = some t ∧ Valid b ev s t out

inductive Lines (b : Bases) (ev : Event) : List String → List Item → Prop
  | last {s} (exit : Record b ev s .stop) : Lines b ev [s,""] []
  | ignore {s ss items} (anon : Record b ev s .skip) (tail : Lines b ev ss items) :
      Lines b ev (s :: ss) items
  | keep {s ss i items} (emit : Record b ev s (.emit i)) (tail : Lines b ev ss items) :
      Lines b ev (s :: ss) (i :: items)

def Trace (b : Bases) (ev : Event) (raw : String) (items : List Item) :=
  Lines b ev (raw.splitOn "\n") items

variable {b : Bases} {ev : Event} {t : Token} {out : Action}
  {s raw : String} {ss : List String} {items : List Item}

private theorem action_iff : action b ev s t = some out ↔ Valid b ev s t out := by
  cases t with
  | exit n =>
    cases ev <;> simp [action,Valid,Option.ite_none_right_eq_some,eq_comm]
  | group n =>
    cases ev <;> simp [action,Valid,Option.ite_none_right_eq_some,eq_comm]
  | literal => simp [action,Valid,eq_comm]
  | _ =>
    simp only [action,Valid,Option.ite_none_right_eq_some,SealReceipt.outside_iff,
      Exterior,Option.some.injEq,and_assoc]
    repeat (apply and_congr_right; intro)
    exact eq_comm

theorem line_iff : line b ev s = some out ↔ Record b ev s out := by
  simp only [line,Record,Option.bind_eq_some,action_iff]

theorem ignored_iff : Record b ev s .skip ↔
    ∃ a, lex s = some (.anonymous a) ∧ Exterior b a 8192 := by
  constructor
  · rintro ⟨t,hit,ok⟩
    cases t <;> simp only [Valid,reduceCtorEq,and_false,and_true] at ok
    exact ⟨_,hit,ok⟩
  · rintro ⟨a,hit,ok⟩
    exact ⟨_,hit,ok,rfl⟩

theorem lines_iff : lines b ev ss = some items ↔ Lines b ev ss items := by
  constructor
  · intro hit
    induction ss generalizing items with
    | nil => contradiction
    | cons s ss ih =>
      rw [lines] at hit
      obtain ⟨op,valid,body⟩ := Option.bind_eq_some.mp hit
      have rule := line_iff.mp valid
      cases op with
      | stop =>
        obtain ⟨rfl,eq⟩ := Option.ite_none_right_eq_some.mp body
        cases Option.some.inj eq
        exact .last rule
      | skip => exact .ignore rule (ih body)
      | emit i =>
        obtain ⟨_,tail,eq⟩ := Option.bind_eq_some.mp body
        cases Option.some.inj eq
        exact .keep rule (ih tail)
  · intro result
    induction result with
    | last rule => simp only [lines,line_iff.mpr rule,bind,Option.some_bind,if_true]
    | ignore rule _ ih => simp only [lines,line_iff.mpr rule,bind,Option.some_bind,ih]
    | keep rule _ ih => simp only [lines,line_iff.mpr rule,bind,Option.some_bind,ih,pure,Option.pure_def]

theorem parse_iff : parse b ev raw = some items ↔ Trace b ev raw items :=
  lines_iff

theorem rounded_exact (n : Nat) :
    (rounded n) % 4096 = 0 ∧ n ≤ rounded n ∧ rounded n < n + 4096 := by
  unfold rounded
  omega

set_option maxRecDepth 4096

private def isAnon : Option Token → Bool
  | some (.anonymous _) => true
  | _ => false

def erased (s : String) := isAnon (lex s)

private theorem effect (h : Record b ev s out) : erased s = decide (out = .skip) := by
  obtain ⟨t,hit,ok⟩ := h
  refine Eq.trans (congrArg isAnon hit) ?_
  cases t <;> simp only [Valid] at ok
  all_goals
    repeat obtain ⟨_,ok⟩ := ok
    rfl

/-- Count every input line, the one final exit, and the empty component
after the last LF. Erased calls are exactly the anonymous allocations. -/
theorem Lines.accounting (h : Lines b ev ss items) :
    ss.length = items.length + (ss.filter erased).length + 2 := by
  induction h with
  | last x =>
    have no : erased "" = false := by decide
    simp [effect x,no]
  | ignore x _ ih => simp [List.filter_cons,effect x]; omega
  | keep x _ ih => simp [List.filter_cons,effect x]; omega

end AbiLean.DiscoverStrace
