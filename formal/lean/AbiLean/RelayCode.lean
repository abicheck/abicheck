/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayImages
import AbiLean.RelayCalls

/-!
# Checked two-site caller and forwarding instructions

A forwarding function tail-jumps to its own PLT. The indirect jump
selects a relocated target in the requester's GOT. Neither jump pushes
a continuation or modifies the argument pointer. Only a reader returns.
-/
namespace AbiLean.RelayFiles
open GnuImage (Image read executable)
open NeededBinding (Target Import Definition)
open NeededMachine (Site Leaf caller initial relative reader)
open RelayPatch (Write Store)
open RelayLink (store)
open RelayWalk (Edge)

structure Frame where
  ptr : Nat
  pltA : Nat
  pltB : Nat
  left : Import
  right : Import
  deriving DecidableEq, Repr

abbrev Caller (app : Image) (f : Frame) : Prop :=
  let m := read app
  let pc := app.entry
  Site m pc f.ptr f.pltA f.left.got ∧ Site m (pc+15) f.ptr f.pltB f.right.got ∧
  caller m (pc+12) = some .save ∧ caller m (pc+27) = some .shift ∧
  caller m (pc+31) = some .add ∧ caller m (pc+34) = some .arg ∧
  caller m (pc+36) = some .number ∧ caller m (pc+41) = some .syscall ∧
  f.left.got ≠ f.right.got ∧ 0x400000 ≤ pc ∧ pc+43 ≤ 0x401000 ∧
  0x400000 ≤ f.ptr ∧ f.ptr+8 ≤ 0x401000 ∧ f.ptr % 4 = 0 ∧
  executable app pc 43 = true ∧ executable app f.pltA 6 = true ∧
  executable app f.pltB 6 = true ∧ executable app f.ptr 8 = true

def decode (i : Input) : Option Frame := do
  let [a,b] := i.client.imports | none
  let m := read i.app
  let pc := i.app.entry
  let .lea ptr ← caller m pc | none
  let .call pltA ← caller m (pc+7) | none
  let .call pltB ← caller m (pc+22) | none
  let f := Frame.mk ptr pltA pltB a b
  if Caller i.app f then some f else none

/-- Signed E9 rel32, then FF 25 disp32 in this object's PLT. -/
abbrev Tail (img : Image) (sym : Definition) (r : Import) (plt : Nat) : Prop :=
  let m := read img
  sym.size = 5 ∧ read img sym.value 1 = some [0xe9] ∧
  relative m (sym.value+1) = some plt ∧ caller m plt = some (.jump r.got) ∧
  initial m r.got = some (plt+6) ∧ executable img plt 6 = true ∧ plt+6 ≤ 4096

def forward (img : Image) (sym : Definition) (r : Import) : Bool :=
  match relative (read img) (sym.value+1) with
  | none => false
  | some plt => decide (Tail img sym r plt)

def load (app : Image) (ptr : Nat) (img : Image) (sym : Definition) : Option Nat := do
  let .mov off width ← reader (read img) sym.value | none
  let value ← ElfCall.word (read app) (ptr+off)
  if Leaf (read app) (read img) ptr sym.value sym.size off width value then
    some value
  else none

def step (i : Input) (ptr : Nat) (m : Store) (t : Target) : Option (Edge Target Nat) := do
  let d ← i.find t.owner
  match d.task with
  | none => return .stop (← load i.app ptr d.img t.sym)
  | some (_,r) =>
    guard (forward d.img t.sym r)
    return .next (← m (some t.owner,r.got))

def execute (i : Input) (m : Store) : Option RelayCalls.Result := do
  let f ← decode i
  let a ← m (none,f.left.got)
  let b ← m (none,f.right.got)
  RelayCalls.calls i.world.targets (step i f.ptr m) a b

end AbiLean.RelayFiles
