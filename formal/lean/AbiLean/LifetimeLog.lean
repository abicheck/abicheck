/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeSymbolic
import AbiLean.LifetimeEvidence
import AbiLean.GnuImage

/-!
# A checked language for serialized file and mapping observations

Names and successful syscall parameters are decimal tokens. The Linux
collector logs the actual values of stores and file writes. A probe's
claimed value is checked only after symbolic execution and is never
used as an input to the machine. Input variables are numbered by their
zero-based line in the complete log.
-/
namespace AbiLean.LifetimeLog
open LifetimeVM
open LifetimeSymbolic (sources)
open LifetimeEvidence (eval determined fill)
open GnuImage (Raw)

inductive Row where
  | handle (op : LifetimeHandles.Action)
  | map (fd start len off : Nat)
  | unmap (start len : Nat)
  | write (fd off : Nat) (value : UInt8)
  | store (addr : Nat) (value : UInt8)
  | read (addr : Nat) (value : Option UInt8)
  deriving Repr, DecidableEq

abbrev Images := Nat → Raw
abbrev Log := List Row

def action (i : Nat) : Row → Action
  | .handle op => .handle op
  | .map f a n off => .map f a n off
  | .unmap a n => .unmap a n
  | .write f off _ => .write f off i
  | .store a _ => .store a i
  | .read a _ => .read a

def operations (log : Log) := log.enum.map (fun pair => action pair.1 pair.2)

def value : Row → Option UInt8
  | .write _ _ b | .store _ b => some b
  | _ => none

def claimed : Row → Option (Option UInt8)
  | .read _ b => some b
  | _ => none

def measure (fs : Images) (log : Log) : Atom → Option UInt8
  | .initial key off => (fs key)[off]?
  | .input i => log[i]?.bind value

def lengths (fs : Images) : Sizes := fun k => (fs k).size

/- Scanning the literal characters once avoids repeated UTF-8 indexing
during kernel reduction of complete archived logs. Only canonical decimal
spellings of unsigned integers and a final newline are accepted. -/
private def fields (c : Char) (s : List Char) :=
  s.foldr (fun a acc => if a = c then [] :: acc else
    match acc with
    | [] => [[a]]
    | h :: t => (a :: h) :: t) [[]]

private def digits (n : Nat) : List Char → Option Nat
  | [] => if n < 2^64 then some n else none
  | a :: xs => if 48 ≤ a.toNat ∧ a.toNat ≤ 57 then
      digits (10*n+(a.toNat-48)) xs else none

private def number : List Char → Option Nat
  | [] => none
  | '0' :: _ :: _ => none
  | xs => digits 0 xs

private def byte (s : List Char) : Option UInt8 := do
  let b ← number s
  if b < 256 then some b.toUInt8 else none

def line (s : List Char) : Option Row := do
  match fields ' ' s with
  | [['p','u','b','l','i','s','h'],p,k] => return .handle (.publish (← number p) (← number k))
  | [['a','l','i','a','s'],a,b] => return .handle (.alias (← number a) (← number b))
  | [['u','n','l','i','n','k'],p] => return .handle (.unlink (← number p))
  | [['a','c','q','u','i','r','e'],p,f] => return .handle (.acquire (← number p) (← number f))
  | [['d','u','p'],a,b] => return .handle (.dup (← number a) (← number b))
  | [['c','l','o','s','e'],f] => return .handle (.close (← number f))
  | [['m','a','p'],f,a,n,o] => return .map (← number f) (← number a) (← number n) (← number o)
  | [['u','n','m','a','p'],a,n] => return .unmap (← number a) (← number n)
  | [['w','r','i','t','e'],f,o,b] => return .write (← number f) (← number o) (← byte b)
  | [['s','t','o','r','e'],a,b] => return .store (← number a) (← byte b)
  | [['r','e','a','d'],a,b] => return .read (← number a) (some (← byte b))
  | [['f','a','u','l','t'],a] => return .read (← number a) none
  | _ => none

def parse (raw : String) : Option Log := do
  let [] :: rev := (fields '\n' raw.toList).reverse | none
  if rev.isEmpty then none else rev.reverse.mapM line

def check (fs : Images) (log : Log) : Option (List (Option Atom)) := do
  let xs ← sources (lengths fs) (operations log)
  let m := measure fs log
  if determined m xs && decide (eval (fill m 0) xs = log.filterMap claimed) then
    some xs
  else none

def verify (fs : Images) (raw : String) := (parse raw).bind (check fs)

def pair (a b : Raw) : Images := fun k =>
  if k = 1 then a else if k = 2 then b else #[]

def name : Option Atom → String
  | none => "-"
  | some (.initial k i) => s!"f:{k}:{i}"
  | some (.input i) => s!"i:{i}"

end AbiLean.LifetimeLog
