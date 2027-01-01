/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedPage
import AbiLean.TimedLookup
import AbiLean.LifetimeOverlay

/-!
# The two reads across the provider's page boundary

File offsets 8188 and 8192 map to virtual offsets 12284 and 12288.
The first relocation privatizes the page containing the first word
and both pointer slots. The other page can still follow the file.
The observations here start at the provider slots. They model no
instruction fetches, system permissions, or file length checks.
-/
namespace AbiLean.TimedWords
open LifetimeVM (State peek page)
open LifetimeHandles (Ref)
open LifetimeOverlay (Loaded Region source)
open LifetimePatches (Untouched)
open TimedPage (Event run patches files before)
open TimedLookup (relative)
open DataMemory (load Contains encode)
open DataPlan (Patch applyAll)

def word (f : Nat → UInt8) (off : Nat) : Nat :=
  DsoLoad.littleEndian [f off,f (off+1),f (off+2),f (off+3)]

theorem word_lt (f : Nat → UInt8) (off : Nat) : word f off < 2^32 := by
  have h := DataMemory.load_bound [f off,f (off+1),f (off+2),f (off+3)]
  change word f off < 256^4 at h
  rwa [show (256:Nat)^4 = 2^32 by decide] at h

def after (s : State UInt8) (r : Ref) (bias q : Nat) (xs : List Event) :=
  run (Loaded s r bias 16384) ((relative bias q).map Event.patch ++ xs)

def observe (t : State UInt8) (bias : Nat) (right : Bool) : Option Nat := do
  let ptr ← load (peek t) (bias + if right then 8200 else 8192) 8
  load (peek t) ptr 4

/-- Includes any sequence of file writes. The other DSOs' stores may
also appear, in any order, if they miss the entire provider mapping. -/
def Outside (bias : Nat) (xs : List Event) :=
  ∀ p ∈ patches xs, p.addr + 8 ≤ bias ∨ bias + 16384 ≤ p.addr

variable {bias q a : Nat} {xs : List Event}

theorem of_files (only : patches xs = []) (bias : Nat) : Outside bias xs := by
  simp [Outside,only]

theorem after_files (s : State UInt8) (r : Ref) (bias q : Nat) (xs : List Event) :
    (after s r bias q xs).files = files s.files xs := by
  rw [after,TimedPage.run_files]
  rfl

private theorem projected (s : State UInt8) (r : Ref) (q : Nat)
    (reg : Region bias 16384) (out : Outside bias xs)
    (inside : bias ≤ a ∧ a < bias + 16384) :
    peek (after s r bias q xs) a =
      applyAll (fun _ => some (files s.files
        (before a ((relative bias q).map Event.patch ++ xs)) r.key
        (DiscoverFootprint.offset (a-bias)))) (relative bias q) a := by
  rw [after, TimedPage.byte (source reg inside s r)]
  have away : ∀ p ∈ patches xs, ¬ DataPlan.Covers p a := by
    intro p hit
    have sep := out p hit
    unfold DataPlan.Covers
    omega
  rw [show patches ((relative bias q).map Event.patch ++ xs) =
        ⟨bias + 8192,bias + 12284⟩ :: ⟨bias + 8200,bias + q⟩ :: patches xs from rfl,
    applyAll,applyAll,DataPlan.frame _ away]
  rfl

private theorem separate (bias q : Nat) : DataPlan.Separate (relative bias q) := by
  simp [relative,DataMemory.Apart]

private theorem slot (s : State UInt8) (r : Ref) (reg : Region bias 16384)
    (out : Outside bias xs) {p : Patch} (hit : p ∈ relative bias q) :
    Contains (peek (after s r bias q xs)) p.addr (encode p.value 8) := by
  intro j lt
  rw [DataMemory.encode_length] at lt
  have inside : bias ≤ p.addr + j ∧ p.addr + j < bias + 16384 := by
    simp [relative] at hit
    rcases hit with rfl | rfl <;> simp <;> omega
  rw [projected s r q reg out inside]
  exact DataPlan.bytes_slot _ (separate bias q) hit j
    (by rwa [DataMemory.encode_length])

theorem pointer_bytes (s : State UInt8) (r : Ref) (q : Nat)
    (reg : Region bias 16384) (out : Outside bias xs) :
    let mem := peek (after s r bias q xs)
    Contains mem (bias+8192) (encode (bias+12284) 8) ∧
    Contains mem (bias+8200) (encode (bias+q) 8) :=
  ⟨slot s r reg out (q := q) (p := ⟨bias+8192,bias+12284⟩) (by simp [relative]),
   slot s r reg out (q := q) (p := ⟨bias+8200,bias+q⟩) (by simp [relative])⟩

theorem pointers (s : State UInt8) (r : Ref) (reg : Region bias 16384)
    (layout : q = 12284 ∨ q = 12288) (out : Outside bias xs) :
    let mem := peek (after s r bias q xs)
    load mem (bias+8192) 8 = some (bias+12284) ∧
    load mem (bias+8200) 8 = some (bias+q) := by
  obtain ⟨left,right⟩ := pointer_bytes s r q reg out
  have bound := reg.1.2.2.2
  have one := left.load_eq
  have two := right.load_eq
  rw [DataMemory.encode_length,DataMemory.encode_value (by omega)] at one two
  exact ⟨one,two⟩

theorem frozen (s : State UInt8) (r : Ref) (q : Nat) (reg : Region bias 16384)
    (out : Outside bias xs) (j : Nat) (lt : j < 4) :
    peek (after s r bias q xs) (bias+12284+j) = some (s.files r.key (8188+j)) := by
  have aligned := reg.1.1
  have inside : bias ≤ bias+12284+j ∧ bias+12284+j < bias + 16384 := by omega
  have away : ∀ p ∈ relative bias q, ¬ DataPlan.Covers p (bias+12284+j) := by
    intro p h
    simp [relative] at h
    rcases h with rfl | rfl <;> simp [DataPlan.Covers] <;> omega
  have stop : ¬ Untouched (bias+12284+j) [⟨bias+8192,bias+12284⟩] := by
    intro all
    apply all _ (List.mem_cons_self _ _) 0 (by decide)
    simp only [page]
    omega
  have cut : before (bias+12284+j) ((relative bias q).map Event.patch ++ xs) = [] := by
    change before _ (.patch ⟨bias+8192,bias+12284⟩ :: .patch ⟨bias+8200,bias+q⟩ :: xs) = []
    rw [before,if_neg stop]
  rw [projected s r q reg out inside,DataPlan.frame _ away,cut,files,
    DiscoverFootprint.offset,if_neg (by omega),show bias+12284+j-bias-4096 = 8188+j by omega]

theorem shared (s : State UInt8) (r : Ref) (q : Nat) (reg : Region bias 16384)
    (out : Outside bias xs) (j : Nat) (lt : j < 4) :
    LifetimePage.Follows (after s r bias q xs) (bias+12288+j) r.key (8192+j) := by
  have aligned := reg.1.1
  have inside : bias ≤ bias+12288+j ∧ bias+12288+j < bias + 16384 := by omega
  rw [after,TimedPage.clean_iff]
  constructor
  · have src := source reg inside s r
    rw [DiscoverFootprint.offset,if_neg (by omega),
      show bias+12288+j-bias-4096 = 8192+j by omega] at src
    exact src
  · intro p hit i limit
    change p ∈ (⟨bias+8192,bias+12284⟩ :: ⟨bias+8200,bias+q⟩ :: patches xs) at hit
    simp only [List.mem_cons] at hit
    rcases hit with rfl | rfl | later
    · simp only [page]; omega
    · simp only [page]; omega
    · have sep := out p later
      unfold page
      omega

private theorem four {mem : DataMemory.Memory} {addr off : Nat} {f : Nat → UInt8}
    (bytes : ∀ j < 4, mem (addr+j) = some (f (off+j))) :
    load mem addr 4 = some (word f off) := by
  have present : Contains mem addr [f off,f (off+1),f (off+2),f (off+3)] := by
    intro j lt
    change j < 4 at lt
    rw [bytes _ lt]
    have : j = 0 ∨ j = 1 ∨ j = 2 ∨ j = 3 := by omega
    rcases this with rfl | rfl | rfl | rfl <;> rfl
  exact present.load_eq

theorem operands (s : State UInt8) (r : Ref) (q : Nat) (reg : Region bias 16384)
    (out : Outside bias xs) :
    let mem := peek (after s r bias q xs)
    load mem (bias+12284) 4 = some (word (s.files r.key) 8188) ∧
    load mem (bias+12288) 4 = some (word (files s.files xs r.key) 8192) := by
  refine ⟨four (frozen s r q reg out),four ?_⟩
  intro j lt
  have value := LifetimePage.follows (shared s r q reg out j lt)
  rwa [after_files] at value

theorem reads (s : State UInt8) (r : Ref) (reg : Region bias 16384)
    (layout : q = 12284 ∨ q = 12288) (out : Outside bias xs) :
    let t := after s r bias q xs
    observe t bias false = some (word (s.files r.key) 8188) ∧
    observe t bias true = some (if q = 12284 then word (s.files r.key) 8188
      else word (files s.files xs r.key) 8192) := by
  obtain ⟨left,right⟩ := pointers s r reg layout out
  obtain ⟨first,second⟩ := operands s r q reg out
  rcases layout with rfl | rfl <;> simp [observe,left,right,first,second]

theorem Outside.glob {readerBias : Nat} (out : Outside bias xs)
    (sep : readerBias+8192 ≤ bias ∨ bias+16384 ≤ readerBias) (right : Bool) :
    Outside bias (.patch (TimedLookup.glob right readerBias bias) :: xs) := by
  intro p hit
  rw [patches,List.mem_cons] at hit
  rcases hit with rfl | later
  · simp only [TimedLookup.glob]
    omega
  · exact out _ later

theorem Outside.append {ys : List Event} (out : Outside bias xs) (later : Outside bias ys) :
    Outside bias (xs ++ ys) := by
  intro p hit
  rw [TimedPage.patches_append,List.mem_append] at hit
  exact hit.elim (out p) (later p)

/-- Successful first opening, with the actual relocation list, followed
by arbitrary file updates and stores outside the provider. The result
describes the provider-side dereference for the selected reader. -/
theorem admitted {l t o : GnuImage.Raw} {i : TimedLookup.Inputs}
    {right : Bool} {readerBias : Nat} (s : State UInt8) (r : Ref)
    (ok : TimedLookup.Admitted l t o i) (ready : TimedLookup.lookup i right = .ready)
    (reg : Region bias 16384) (sep : readerBias+8192 ≤ bias ∨ bias+16384 ≤ readerBias)
    (out : Outside bias xs) :
    let plan := TimedLookup.effects i right false readerBias bias
    let final := run (Loaded s r bias 16384) (plan.map Event.patch ++ xs)
    observe final bias right = some
      (if right = false ∨ i.d.q = 12284 then word (s.files r.key) 8188
       else word (files s.files xs r.key) 8192) := by
  let glob := TimedLookup.glob right readerBias bias
  have outside := out.glob sep right
  have plan : TimedLookup.effects i right false readerBias bias =
      relative bias i.d.q ++ [glob] := by
    rw [TimedLookup.effects_eq ok,ready]
    rfl
  dsimp only
  rw [plan,List.map_append,List.append_assoc]
  obtain ⟨first,second⟩ := reads s r reg ok.addends.2 outside
  cases right
  · exact first
  · simpa only [Bool.true_eq_false, false_or, files] using second

/-- Two successful lookups using the same decoded tables, in either
order. The caller supplies the fact that the provider stays loaded.
File updates may occur between openings and before the observation.
Fresh decoding under mutations is a separate requirement. -/
theorem both {l t o : GnuImage.Raw} {i : TimedLookup.Inputs}
    {b₁ b₂ : Nat} {ys : List Event} (s : State UInt8) (r : Ref)
    (ok : TimedLookup.Admitted l t o i)
    (ready : ∀ right, TimedLookup.lookup i right = .ready)
    (reg : Region bias 16384)
    (sep₁ : b₁+8192 ≤ bias ∨ bias+16384 ≤ b₁)
    (sep₂ : b₂+8192 ≤ bias ∨ bias+16384 ≤ b₂)
    (out : Outside bias xs) (later : Outside bias ys) (first : Bool) :
    let one := TimedLookup.effects i first false b₁ bias
    let two := TimedLookup.effects i (!first) true b₂ bias
    let final := run (Loaded s r bias 16384)
      (one.map Event.patch ++ xs ++ two.map Event.patch ++ ys)
    observe final bias false = some (word (s.files r.key) 8188) ∧
    observe final bias true = some (if i.d.q = 12284 then word (s.files r.key) 8188
      else word (files s.files (xs ++ ys) r.key) 8192) := by
  let p := TimedLookup.glob first b₁ bias
  let t := TimedLookup.glob (!first) b₂ bias
  have one : TimedLookup.effects i first false b₁ bias = relative bias i.d.q ++ [p] := by
    rw [TimedLookup.effects_eq ok,ready]
    rfl
  have two : TimedLookup.effects i (!first) true b₂ bias = [t] := by
    rw [TimedLookup.effects_eq ok,ready]
    rfl
  have outside := (out.append (later.glob sep₂ (!first))).glob sep₁ first
  dsimp only
  simp only [one,two,List.map_append,List.append_assoc]
  have h := reads s r reg ok.addends.2 outside
  rw [TimedPage.files_append]
  simpa only [files,TimedPage.files_append] using h

end AbiLean.TimedWords
