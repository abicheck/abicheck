/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedLookup
import AbiLean.LifetimeLog

/-!
# Repeated local opens by one already built client

A publication selects one of five persistent objects. The only mutable
object is the original one. Its two words can be written via a retained
file descriptor even after the pathname moves. Commands never contain
expected results. Counts are limited to at most one handle per reader.
-/
namespace AbiLean.TimedSession
open GnuImage (Raw)
open TimedLookup (Status Inputs lookup Admitted)
open LifetimeLog (fields number)

inductive Key where
  | old | fresh | peer | slot | wrong
  deriving Repr, DecidableEq

structure Info where
  a : Status
  b : Status
  q : Nat
  first : Nat
  second : Nat
  deriving Repr, DecidableEq

abbrev Catalog := Key → Info
abbrev Pair := Nat × Nat

def word (o : Raw) (i : Nat) := DsoLoad.littleEndian
  [o[i]?.getD 0,o[i+1]?.getD 0,o[i+2]?.getD 0,o[i+3]?.getD 0]

def info (i : Inputs) (o : Raw) : Info :=
  ⟨lookup i false,lookup i true,i.d.q,word o 8188,word o 8192⟩

def summary (l r o : Raw) : Option Info :=
  if o.size = 13088 then (TimedLookup.parse l r o).map (info · o) else none

theorem summary_iff {l r o : Raw} {v : Info} :
    summary l r o = some v ↔ o.size = 13088 ∧ ∃ i, Admitted l r o i ∧ info i o = v := by
  simp only [summary,Option.ite_none_right_eq_some,Option.map_eq_some',TimedLookup.parse_iff]

inductive Command where
  | publish (key : Key)
  | openReader (right : Bool)
  | close (right : Bool)
  | write (a b : Nat)
  | read (right : Bool)
  deriving Repr, DecidableEq

inductive Answer where
  | ack
  | opened (status : Status)
  | value (x : Nat)
  deriving Repr, DecidableEq

abbrev Row := Command × Answer

def side : List Char → Option Bool
  | ['a'] => some false
  | ['b'] => some true
  | _ => none

def word32 (cs : List Char) : Option Nat := do
  let n ← number cs
  if n < 2^32 then some n else none

def line (cs : List Char) : Option Row := do
  match fields ' ' cs with
  | [['p','u','b','l','i','s','h'],name] =>
    let k ← match name with
      | ['o','l','d'] => some Key.old
      | ['n','e','w'] => some .fresh
      | ['p','e','e','r'] => some .peer
      | ['s','l','o','t'] => some .slot
      | ['v','e','r','s','i','o','n'] => some .wrong
      | _ => none
    return (.publish k,.ack)
  | [['o','p','e','n'],f,res] =>
    let right ← side f
    let st ← match res,right with
      | ['o','k'],_ => some Status.ready
      | ['v','e','r','s','i','o','n'],_ => some .version
      | ['p','e','e','r'],true | ['s','l','o','t'],false => some .symbol
      | _,_ => none
    return (.openReader right,.opened st)
  | [['c','l','o','s','e'],f] => return (.close (← side f),.ack)
  | [['w','r','i','t','e'],a,b] => return (.write (← word32 a) (← word32 b),.ack)
  | [['r','e','a','d'],f,x] => return (.read (← side f),.value (← word32 x))
  | _ => none

def parse (raw : String) : Option (List Row) := do
  let [] :: rows := (fields '\n' raw.toList).reverse | none
  if rows.isEmpty then none else rows.reverse.mapM line

structure Lease where
  key : Key
  atOpen : Option Pair
  left : Bool
  right : Bool
  deriving Repr, DecidableEq

def Lease.has (p : Lease) (right : Bool) := if right then p.right else p.left

def Lease.set (p : Lease) (right live : Bool) : Lease :=
  if right then {p with right := live} else {p with left := live}

structure State where
  path : Option Key
  old : Option Pair
  pin : Option Lease
  deriving Repr, DecidableEq

def start : State := ⟨none,none,none⟩

def select (s : State) : Option Lease := match s.pin with
  | some p => some p
  | none => s.path.map (fun k => ⟨k,s.old,false,false⟩)

def current (c : Catalog) (k : Key) (old : Option Pair) :=
  let orig := ((c k).first,(c k).second)
  if k = .old then old.getD orig else orig

def read (c : Catalog) (s : State) (p : Lease) (right : Bool) :=
  if right && (c p.key).q == 12288 then (current c p.key s.old).2
  else (current c p.key p.atOpen).1

def bindResult (s : State) (p : Lease) (right : Bool) (status : Status) :=
  if status = .ready then {s with pin := some (p.set right true)} else s

def release (s : State) (p : Lease) (right : Bool) : State :=
  let q := p.set right false
  {s with pin := if q.left || q.right then some q else none}

def step (c : Catalog) (s : State) : Command → Option (State × Answer)
  | .publish k => some ({s with path := some k},.ack)
  | .write a b => if a < 2^32 ∧ b < 2^32 then
      some ({s with old := some (a,b)},.ack) else none
  | .openReader right => do
    let p ← select s
    if p.has right then none else
      let status := if right then (c p.key).b else (c p.key).a
      some (bindResult s p right status,.opened status)
  | .read right => do
    let p ← s.pin
    if p.has right then some (s,.value (read c s p right)) else none
  | .close right => do
    let p ← s.pin
    if p.has right then some (release s p right,.ack) else none

def execute (c : Catalog) (s : State) : List Command → Option (State × List Answer)
  | [] => some (s,[])
  | a :: xs => do
    let (t,b) ← step c s a
    let (u,out) ← execute c t xs
    return (u,b :: out)

def accept (c : Catalog) (log : String) : Bool :=
  match parse log with
  | none => false
  | some rows =>
    match execute c start (rows.map Prod.fst) with
    | none => false
    | some (s,out) => s.pin.isNone && decide (out = rows.map Prod.snd)

end AbiLean.TimedSession
