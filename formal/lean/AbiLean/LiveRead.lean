/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveLayout

/-!
# Current bytes to lookup inputs

The fixed program headers locate PT_DYNAMIC. The fetched tags locate
all later tables. A check local to each image suffices for every legal
placement, including both owners when only one supplies a definition.
-/
namespace AbiLean.LiveRead
open AliasFiles (Base Host Data Primary Supplied)
open LiveTags (windows refresh get restored tables)
open LiveMap (Maps Family)
open LiveLayout (Fits same)
open OwnerPlacement (Bases Placed)
open DataMemory (Memory)
open DataPlan (Patch applyAll)
open GnuImage (Image)
open RelayFiles (File)

def app (i : Image) := windows i (LiveSlices.client i)
def reader (i : Image) := windows i (LiveSlices.reader i)
def leaf (i : Image) := windows i (LiveSlices.owner i)

def fixed (u : Base) :=
  LiveLayout.guard u .app (app u.app) &&
  LiveLayout.guard u .left (reader u.left) &&
  LiveLayout.guard u .right (reader u.right)

/-- Data objects have two relocation slots fixed by the grammar.
This test is independent of the host and which leaf wins lookup. -/
def data (i : Image) :=
  (leaf i).all fun w =>
    decide (0 ≤ w.start ∧ w.start+w.size ≤ 16384) &&
      [8192,8200].all fun y => decide (w.start+w.size ≤ y ∨ y+8 ≤ w.start)

theorem required (u : Base) (i : Image) :
    LiveLayout.guard u .owner (leaf i) = data i := rfl

theorem earlier (u : Base) (i : Image) :
    LiveLayout.guard u .extra (leaf i) = data i := rfl

def headOK (h : Host) := (AliasFiles.parseBase h).any fixed
def fileOK (f : File) := (PageImage.parse f.2).any data

def extraOK : Option File → Bool
  | none => true
  | some f => fileOK f

def guard (h : Host) (c pre : Option File) :=
  match c with
  | none => true
  | some f => headOK h && fileOK f && extraOK pre

def client (i : Image) (m : Memory) := do
  let j ← refresh i (get m 0)
  LiveSlices.clientData j (get m 0)

def pic (i : Image) (bias : Nat) (m : Memory) := do
  let j ← refresh i (get m bias)
  LiveSlices.readerData j (get m bias)

def provider (i : Image) (bias : Nat) (m : Memory) := do
  let j ← refresh i (get m bias)
  LiveSlices.ownerData j (get m bias)

/-- Read the client imports, the two dependency and version requests,
the reader relocation records and their exported symbols again.
The instruction frame stays fixed and supplies no lookup records. -/
def host (u : Base) (b : Bases) (m : Memory) : Option Base := do
  let c ← client u.app m
  let a ← pic u.left b.left m
  let r ← pic u.right b.right m
  let [s] := a.lib.symbols | none
  let [t] := r.lib.symbols | none
  return {u with client := c, a := a, b := r, symA := s, symB := t}

variable {h : Host} {u : Base} {f g : File} {d t : Data} {b : Bases}
  {m m' : Memory} {ps : List Patch} {bias : Nat}

theorem fixed_iff (base : Primary h u) : headOK h = true ↔ fixed u = true := by
  simp [headOK,AliasFiles.parseBase_iff.mpr base]

theorem leaf_iff (file : OwnerFiles.Leaf f d) : fileOK f = true ↔ data d.img = true := by
  simp [fileOK,(PageImage.parse_iff _ _).mpr file.1]

theorem single_iff (base : Primary h u) (file : Supplied u f d) :
    guard h (some f) none = true ↔ fixed u = true ∧ data d.img = true := by
  simp only [guard,extraOK,Bool.and_eq_true,fixed_iff base,leaf_iff (OwnerFiles.leaf file),
    and_true]

theorem dual_iff (base : Primary h u) (file : Supplied u f d) (pre : OwnerFiles.Preload u g t) :
    guard h (some f) (some g) = true ↔
    fixed u = true ∧ data d.img = true ∧ data t.img = true := by
  simp only [guard,extraOK,Bool.and_eq_true,fixed_iff base,leaf_iff (OwnerFiles.leaf file),
    leaf_iff pre.1,and_assoc]

theorem readClient {i : Image} {raw c} (profile : GnuImage.Profile raw true i)
    (typed : GnuTables.Executable i c) (maps : Maps m i 0)
    (ok : LiveTags.Same m m' 0 (app i)) : client i m' = some c := by
  have tags := restored (LiveTags.ordinary profile) maps ok
  have rows := tables i maps (LiveSlices.client_ok typed) ok
  simp only [client,bind,tags,Option.some_bind,LiveSlices.client_again typed rows]

theorem readPic {i : Image} {raw r} (profile : GnuImage.Profile raw false i)
    (typed : DataTables.Reader i r) (maps : Maps m i bias)
    (ok : LiveTags.Same m m' bias (reader i)) : pic i bias m' = some r := by
  have tags := restored (LiveTags.ordinary profile) maps ok
  have rows := tables i maps (LiveSlices.reader_ok typed) ok
  simp only [pic,bind,tags,Option.some_bind,LiveSlices.reader_again typed rows]

theorem readProvider (file : OwnerFiles.Leaf f d) (maps : Maps m d.img bias)
    (ok : LiveTags.Same m m' bias (leaf d.img)) : provider d.img bias m' = some d := by
  have tags := restored (LiveTags.leaf file.1) maps ok
  have rows := tables d.img maps (LiveSlices.owner_ok file.2) ok
  simp only [provider,bind,tags,Option.some_bind,LiveSlices.owner_again file.2 rows]

theorem readHost (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (maps : Family m u d b.toBases) (safe : fixed u = true) (fits : Fits u b ps) :
    host u b (applyAll m ps) = some u := by
  have valid := AliasPlacement.valid base file
  simp only [fixed,Bool.and_eq_true] at safe
  obtain ⟨ap,c,_,lp,a,sa,rp,r,sr,_⟩ := base
  have ac := readClient ap c maps.app (same placed valid safe.1.1 fits)
  have al := readPic lp a maps.left (same placed valid safe.1.2 fits)
  have ar := readPic rp r maps.right (same placed valid safe.2 fits)
  simp only [host,bind,ac,al,ar,Option.some_bind,sa,sr]
  <;> rfl

theorem readOwner (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (maps : Maps m d.img b.owner) (safe : data d.img = true) (fits : Fits u b ps) :
    provider d.img b.owner (applyAll m ps) = some d :=
  readProvider (OwnerFiles.leaf file) maps (same placed (AliasPlacement.valid base file)
    ((required u d.img).trans safe) fits)

theorem readExtra (base : Primary h u) (file : Supplied u f d) (pre : OwnerFiles.Preload u g t)
    (placed : Placed b) (maps : Maps m t.img b.extra) (safe : data t.img = true)
    (fits : Fits u b ps) : provider t.img b.extra (applyAll m ps) = some t :=
  readProvider pre.1 maps (same placed (AliasPlacement.valid base file)
    ((earlier u t.img).trans safe) fits)

end AbiLean.LiveRead
