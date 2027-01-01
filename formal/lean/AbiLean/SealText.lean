/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealAligned

/-!
# Byte-exact glibc diagnostic suffixes for the test names

Use the original path strings and diagnostic PID field as data.
File discovery precedes this suffix. No assumption on write boundaries
is made, including for a binding printed with two different writev calls.
-/
namespace AbiLean.SealText
open SealScript (Mark Request)
open LiveSpace (Site)
open OwnerPlacement (Bases)
open SealReceipt (Calls symbol)
open SealDomain (page)

structure Names where
  stamp : String
  path : Site → String

def reader : Request → Site
  | .peer => .right
  | .slot => .left
  | .readA | .readB => .app

def diagnostic (n : Names) : Mark → String
  | .absent =>
    n.path .app ++ ": error while loading shared libraries: libshared.so.1: " ++
      "cannot open shared object file: No such file or directory\n"
  | .check a b =>
    n.stamp ++ "checking for version `TAG_1.0' in file " ++ n.path b ++
      " [0] required by file " ++ n.path a ++ " [0]\n"
  | .reject s =>
    let why := "version `TAG_1.0' not found (required by " ++ n.path s ++ ")"
    n.stamp ++ n.path .owner ++ ": error: version lookup error: " ++ why ++ " (continued)\n" ++
      n.path .app ++ ": " ++ n.path .owner ++ ": " ++ why ++ "\n"
  | .beginObject s => n.stamp ++ "\n" ++ n.stamp ++ "relocation processing: " ++ n.path s ++ "\n"
  | .bind q s => n.stamp ++ "binding file " ++ n.path (reader q) ++ " [0] to " ++
      n.path s ++ " [0]: normal symbol `" ++ symbol q ++ "' [TAG_1.0]\n"
  | .missing q =>
    let who := n.path (reader q)
    let why := "undefined symbol: " ++ symbol q ++ ", version TAG_1.0"
    n.stamp ++ who ++ ": error: symbol lookup error: " ++ why ++ " (fatal)\n" ++
      n.path .app ++ ": symbol lookup error: " ++ who ++ ": " ++ why ++ "\n"
  | .seal _ => ""

def line (n : Names) (e : Mark) := (diagnostic n e).toUTF8.data.toList

def initLine (n : Names) (s : Site) :=
  (n.stamp ++ "\n" ++ n.stamp ++ "calling init: " ++ n.path s ++ "\n" ++
    n.stamp ++ "\n").toUTF8.data.toList

def body (n : Names) (events : List Mark) := events.flatMap (line n)

def text (n : Names) (events : List Mark) :=
  body n events ++
    if Mark.seal .app ∈ events then
      initLine n .owner ++ initLine n .right ++ initLine n .left ++
        (if Mark.seal .extra ∈ events then initLine n .extra else [])
    else []

def offsets (n : Names) (b : Bases) (pos : Nat) :
    List Mark → List SealOffsets.Mark
  | [] => []
  | e :: es =>
    let rest := offsets n b (pos + (line n e).length) es
    match e with
    | .seal s => (pos,page b s,4096) :: rest
    | _ => rest

/-- A split immediately before a seal gives its exact byte position.
The length of the preceding list of calls also identifies the occurrence. -/
theorem split (n : Names) (b : Bases) (pos : Nat) (es fs : List Mark) :
    offsets n b pos (es ++ fs) = offsets n b pos es ++
      offsets n b (pos + (body n es).length) fs := by
  induction es generalizing pos with
  | nil => simp [body,offsets]
  | cons e es ih =>
    cases e <;> rw [List.cons_append,offsets,offsets,ih] <;>
      simp [body,Nat.add_assoc]

theorem at_seal (n : Names) (b : Bases) (pos : Nat) (es fs : List Mark) (s : Site) :
    (offsets n b pos (es ++ .seal s :: fs))[(offsets n b pos es).length]? =
      some (pos + (body n es).length,page b s,4096) := by
  rw [split,List.getElem?_append_right (Nat.le_refl _),Nat.sub_self]
  simp [offsets]

def matchesLog (raw : Array UInt8) (n : Names) (b : Bases)
    (events : List Mark) (calls : List SealOffsets.Mark) (tail : Calls) : Bool :=
  let bytes := text n events
  let pos := raw.size - bytes.length
  decide (SealOffsets.Boundary raw pos) &&
    raw.toList.drop pos == bytes &&
    calls == offsets n b pos events ++ tail.map (fun q => (pos + (body n events).length,q))

def Suffix (raw : Array UInt8) (n : Names) (b : Bases)
    (events : List Mark) (calls : List SealOffsets.Mark) (tail : Calls) :=
  ∃ pre, raw.toList = pre ++ text n events ∧ SealOffsets.Boundary raw pre.length ∧
    calls = offsets n b pre.length events ++
      tail.map (fun q => (pre.length + (body n events).length,q))

theorem matches_iff {raw : Array UInt8} {n : Names} {b : Bases}
    {events : List Mark} {calls : List SealOffsets.Mark} {tail : Calls} :
    matchesLog raw n b events calls tail = true ↔ Suffix raw n b events calls tail := by
  simp only [matchesLog,Bool.and_eq_true,beq_iff_eq,decide_eq_true_eq]
  constructor
  · rintro ⟨⟨bound,eq⟩,calls⟩
    let pos := raw.size - (text n events).length
    have len : (raw.toList.take pos).length = pos := by
      simp only [List.length_take,Array.length_toList,Nat.min_eq_left (show pos ≤ raw.size by
        unfold pos; omega)]
    refine ⟨raw.toList.take pos,?_,by rw [len]; exact bound,by rw [len]; exact calls⟩
    exact (List.take_append_drop pos raw.toList).symm.trans (by rw [show raw.toList.drop pos = _ from eq])
  · rintro ⟨pre,eq,bound,calls⟩
    have len := congrArg List.length eq
    simp only [Array.length_toList,List.length_append] at len
    rw [len,Nat.add_sub_cancel,eq,List.drop_left]
    exact ⟨⟨bound,rfl⟩,calls⟩

end AbiLean.SealText
