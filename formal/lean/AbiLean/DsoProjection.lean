/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoTables
import AbiLean.DsoCall

/-!
# A versioned replacement with one possible provider

Input consists of a complete executable, one directory entry name and
its complete ELF bytes. Absence is relative to this closed search space.
A SONAME alias is outside the profile. Only a matching, supported pair
gets a relocation. Full version strings are compared across objects.
-/
namespace AbiLean.DsoProjection
open DsoLoad DsoTables DsoCall

inductive Outcome where
  | absent
  | version
  | symbol
  | returned (slot : Nat) (o : Observation)
  deriving DecidableEq, Repr

/-- The raw GOT as aligned words in the writable segment. -/
def words (c : Image) : Words := fun va =>
  if va % 8 = 0 then (ElfLoad.window c.rw va 8).map littleEndian else none

def request (file : Bytes) : Option (Image × Need) := do
  let c ← parse file true
  let n ← need c
  guard (words c n.got = some 0)
  return (c,n)

def offer (file : Bytes) : Option (Image × Export) := do
  let d ← parse file false
  let e ← provide d
  return (d,e)

def resolve (c : Image) (n : Need) (d : Image) (e : Export) : Option Outcome :=
  if n.library ≠ e.library then none
  else if n.version ≠ e.version then some .version
  else if n.name ≠ e.name then some .symbol
  else (check c.rx d.rx n.got e.value e.size).map (.returned n.got)

def inspect (client filename provider : Bytes) : Option Outcome :=
  (request client).bind fun p =>
    if p.2.library ≠ filename then some .absent
    else (offer provider).bind fun q => resolve p.1 p.2 q.1 q.2

theorem request_iff (file : Bytes) (c : Image) (n : Need) :
    request file = some (c,n) ↔
    parse file true = some c ∧ need c = some n ∧ words c n.got = some 0 := by
  simp [request,bind,Option.bind_eq_some,guard,pure,Alternative.failure]
  constructor
  · rintro ⟨_,a,_,b,z,rfl,rfl⟩; exact ⟨a,b,z⟩
  · rintro ⟨a,b,z⟩; exact ⟨_,a,_,b,z,rfl,rfl⟩

theorem offer_iff (file : Bytes) (d : Image) (e : Export) :
    offer file = some (d,e) ↔ parse file false = some d ∧ provide d = some e := by
  simp [offer,bind,Option.bind_eq_some,pure]

theorem resolved_iff (c : Image) (n : Need) (d : Image) (e : Export)
    (slot : Nat) (o : Observation) :
    resolve c n d e = some (.returned slot o) ↔
    n.library = e.library ∧ n.version = e.version ∧ n.name = e.name ∧
    n.got = slot ∧ Shape c.rx d.rx slot e.value e.size o := by
  by_cases a : n.library = e.library
  · by_cases b : n.version = e.version
    · by_cases f : n.name = e.name
      · by_cases eq : n.got = slot
        · simp [resolve,a,b,f,eq,Option.map_eq_some,check_iff]
        · simp [resolve,a,b,f,eq,Option.map_eq_some]
      · simp [resolve,a,b,f]
    · simp [resolve,a,b]
  · simp [resolve,a]

/-- A single candidate with a mismatched version fails before the
symbol is bound. The indices assigned in each object need not coincide. -/
theorem version_iff (c : Image) (n : Need) (d : Image) (e : Export) :
    resolve c n d e = some .version ↔ n.library = e.library ∧ n.version ≠ e.version := by
  by_cases a : n.library = e.library <;> by_cases b : n.version = e.version <;>
    by_cases f : n.name = e.name <;> simp [resolve,a,b,f,Option.map_eq_some]

theorem symbol_iff (c : Image) (n : Need) (d : Image) (e : Export) :
    resolve c n d e = some .symbol ↔
    n.library = e.library ∧ n.version = e.version ∧ n.name ≠ e.name := by
  by_cases a : n.library = e.library <;> by_cases b : n.version = e.version <;>
    by_cases f : n.name = e.name <;> simp [resolve,a,b,f,Option.map_eq_some]

end AbiLean.DsoProjection
