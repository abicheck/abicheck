import AbiLean.DataObjects
import AbiLean.PointerConversion
import AbiLean.SymbolBinding
import AbiLean.UnnamedRecords

/- Tables for tests/test_formal_edit_rules.py, one per argument. Each row is
computed by the definitions the theorems are about. -/
open AbiLean AbiLean.Layout

def yes (b : Bool) : String := if b then "1" else "0"
def row (cells : List String) : IO Unit := IO.println (",".intercalate cells)
def spelled (ts : List FType) : String := " ".intercalate (ts.map FType.name)

namespace Reserved
open ReservedSpace

def fChar : Field := ⟨tChar, .int⟩
def fShort : Field := ⟨tShort, .int⟩

def befores : List (List Field) := [[], [fInt], [fFloat], [fDouble]]
def reserved : List Field := [fInt, ints 2, ints 3, fLong]
def runs : List (List Field) :=
  [[], [fInt], [fInt, fInt], [fInt, ints 2], [fChar, fShort], [ints 4], [fLong], [fFloat],
    [fDouble]]
def nexts : List Field := [fInt, fFloat, fDouble]

/-- Every hypothesis of `passing_kept`. Eightbytes 0 to 5 hold any row. -/
def covered (pre : List Field) (old : Field) (new : List Field) (next : Field) : Bool :=
  let start := endFrom 0 (types pre)
  let target := nextOffset (types (pre ++ [old])) next.type
  let stop := endFrom 0 (types (pre ++ new))
  decide (stop ≤ target ∧ target < stop + next.type.align) &&
    maxAlign (types (pre ++ new ++ [next])) == maxAlign (types (pre ++ [old] ++ [next])) &&
    new.all (·.cls == old.cls) &&
    (List.range 6).all fun k =>
      (pieces start [old]).any (·.meets k) == (pieces start new).any (·.meets k)

def main : IO Unit := do
  row ["before", "reserved", "new", "next", "old_next", "new_next", "old_size", "new_size",
    "old_align", "new_align", "before_passed_same", "next_passed_same", "covered"]
  for pre in befores do for old in reserved do for new in runs do for next in nexts do
    let o := pre ++ [old] ++ [next]
    let n := pre ++ new ++ [next]
    let at' := fun region => nextOffset (types (pre ++ region)) next.type
    row [spelled (types pre), old.type.name, spelled (types new), next.type.name,
      s!"{at' [old]}", s!"{at' new}", s!"{Layout.sizeOf (types o)}", s!"{Layout.sizeOf (types n)}",
      s!"{maxAlign (types o)}", s!"{maxAlign (types n)}", yes (passed o 0 == passed n 0),
      yes (passed o (at' [old]) == passed n (at' new)), yes (covered pre old new next)]
end Reserved

def unnamed : IO Unit := do
  let scalars := [tChar, tShort, tInt, tDouble]
  row ["before", "first", "second", "next", "flat", "wrapped", "in_place"]
  for pre in [[], [tChar], [tInt], [tDouble], [tInt, tChar]] do
    for a in scalars do for b in scalars do for next in [tChar, tInt, tDouble] do
      let start := endFrom 0 pre
      let flat := offsetsFrom start [a, b, next]
      let wrapped := UnnamedRecords.promoted pre [a, b] ++
        (offsetsFrom start [UnnamedRecords.wrapper [a, b], next]).drop 1
      let cell := fun (l : List Nat) => " ".intercalate (l.map toString)
      row [spelled pre, a.name, b.name, next.name, cell flat, cell wrapped,
        yes (alignUp start a.align % maxAlign [a, b] == 0)]

def aliases : IO Unit := do
  row ["target", "attribute", "offset", "next", "size", "align"]
  for t in [tChar, tShort, tInt, tDouble] do
    for attr in [none, some 1, some 2, some 4, some 8, some 16, some 64] do
      let s := DataObjects.embedding [tChar] [tChar] t.size (DataObjects.effective attr t.align)
      row (t.name :: (attr.map toString).getD "" ::
        ((offsets s).drop 1 ++ [Layout.sizeOf s, maxAlign s]).map toString)

namespace Pointers
open PointerConversion

def all : List Pointer :=
  [Base.void, .object 0, .object 1].flatMap fun b =>
    [false, true].flatMap fun first =>
      ⟨b, first, []⟩ :: [false, true].map fun deep => ⟨b, first, [deep]⟩

def spell (p : Pointer) : String :=
  let base := match p.base with | .void => "void" | .object 0 => "struct H" | .object _ => "struct G"
  let q := fun b => if b then " const" else ""
  match p.deeper with
  | [] => base ++ q p.first ++ " *"
  | d :: _ => base ++ q d ++ " *" ++ q p.first ++ " *"

def main : IO Unit := do
  row ["from", "to", "c", "cpp"]
  for p in all do for q in all do row [spell p, spell q, yes (c p q), yes (cpp p q)]
end Pointers

namespace Binding
open SymbolBinding

def main : IO Unit := do
  row ["v1", "v2", "default", "old_program", "new_program"]
  let old : Library Nat := [⟨"f", "V1", true, 1⟩]
  for v1 in [none, some 1, some 2] do for v2 in [none, some 1, some 2] do
    for default in ["V1", "V2"] do
      let entry := fun v (d : Option Nat) =>
        d.toList.map fun d => (⟨"f", v, v == default, d⟩ : Entry Nat)
      let new := entry "V1" v1 ++ entry "V2" v2
      let cell := fun (d : Option Nat) => (d.map toString).getD ""
      -- A library whose symbol has no default version cannot be linked to.
      if new.any (·.default) then
        row [cell v1, cell v2, default, cell (run id old new "f"), cell (run id new new "f")]
end Binding

def main : List String → IO Unit
  | ["reserved"] => Reserved.main
  | ["unnamed"] => unnamed
  | ["alias"] => aliases
  | ["pointers"] => Pointers.main
  | ["binding"] => Binding.main
  | _ => throw (IO.userError "expected reserved, unnamed, alias, pointers or binding")
