/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverFormat
import AbiLean.DiscoverOverlay

/-!
# Tie each diagnostic link map and mapping request to the same ELF file

The selected files must fit both the linker's program header layout and
the two file-backed mmap calls used by this build. Even a failed search
for the shared provider has mapped the readers and any earlier object.
-/
namespace AbiLean.DiscoverImages
open DiscoverFormat (need)
open DiscoverMap (Geometry)
open RelayFiles (File)
open OwnerPath (Search Chosen select)
open AliasFiles (Host)

abbrev Shape := DiscoverMap.Layout

structure Maps where
  left : Shape
  right : Shape
  owner : Option Shape
  extra : Option Shape

def size (exec : Bool) := if exec then 8192 else 16384

def Fits (f : File) (exec : Bool) (m : Shape) :=
  Geometry f.2 m ∧ m.size = size exec ∧ DiscoverOverlay.Profile f.2 exec m.size

def read (f : File) (exec : Bool) : Option Shape :=
  (DiscoverMap.decode f.2).filter fun m =>
    m.size == size exec && DiscoverOverlay.check f.2 exec m.size

def Optional : Option File → Option Shape → Prop
  | none, none => True
  | some f, some m => Fits f false m
  | _,_ => False

def optional : Option File → Option (Option Shape)
  | none => some none
  | some f => some <$> read f false

def Images (h : Host) (s : Search) (pre : Option File) (ms : Maps) :=
  Fits h.left true ms.left ∧ Fits h.right true ms.right ∧
  (∃ c, Chosen s need c ∧ Optional c ms.owner) ∧ Optional pre ms.extra

def inspect (h : Host) (s : Search) (pre : Option File) : Option Maps := do
  let a ← read h.left true
  let b ← read h.right true
  let d ← optional (select s need)
  let t ← optional pre
  return ⟨a,b,d,t⟩

theorem read_iff {f : File} {exec : Bool} {m : Shape} :
    read f exec = some m ↔ Fits f exec m := by
  simp [read,Fits,DiscoverMap.decode_iff,DiscoverOverlay.check_iff]

theorem optional_iff {c : Option File} {m : Option Shape} :
    optional c = some m ↔ Optional c m := by
  cases c <;> cases m <;> simp [optional,Optional,read_iff]

theorem inspect_iff {h : Host} {s : Search} {pre : Option File} {ms : Maps} :
    inspect h s pre = some ms ↔ Images h s pre ms := by
  rcases ms with ⟨a,b,d,t⟩
  simp [inspect,Images,Option.bind_eq_some,← OwnerPath.select_iff,← read_iff,← optional_iff]
  constructor
  · rintro ⟨_,x,_,y,_,z,_,w,rfl,rfl,rfl,rfl⟩
    exact ⟨x,y,z,w⟩
  · rintro ⟨x,y,z,w⟩
    exact ⟨_,x,_,y,_,z,_,w,rfl,rfl,rfl,rfl⟩

end AbiLean.DiscoverImages
