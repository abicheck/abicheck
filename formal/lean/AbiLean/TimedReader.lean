/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedWords

/-!
# A placed PIC reader from function entry through RET

The immutable reader and the private provider have disjoint mappings.
The reader projection uses the relocation effects of its own opening.
The provider projection starts at its first opening, with subsequent
file writes on the provider timeline. Both projections contribute to
one operand byte map. We verify that instruction bytes decoded from
the reader image agree with the placed bytes after relocation.

The call starts at the unique exported function with an outstanding
continuation. Caller code, a physical stack, and access policy outside
the ELF image checks lie outside this fragment.
-/
namespace AbiLean.TimedReader
open TimedLookup (Inputs Admitted reader image lookup effects relative glob)
open GnuImage (Raw Image read writable)
open LifetimeVM (State peek)
open LifetimeHandles (Ref)
open TimedPage (Event patches files)
open TimedWords (word after observe)
open DataMemory (Memory load)
open DataPlan (Patch applyAll)
open NeededMachine (Cpu)

def Placed (rb ob : Nat) : Prop :=
  DsoCall.Bias rb ∧ DsoCall.Bias ob ∧ ob+16384 ≤ 2^47 ∧
    (rb+8192 ≤ ob ∨ ob+16384 ≤ rb)

def memory (i : Inputs) (right loaded : Bool) (rb ob : Nat)
    (s : State UInt8) (r : Ref) (xs : List Event) : Memory := fun a =>
  if rb ≤ a ∧ a < rb+8192 then
    applyAll (fun j => DataImage.byte (image i right) (j-rb))
      (effects i right loaded rb ob) a
  else if ob ≤ a ∧ a < ob+16384 then peek (after s r ob i.d.q xs) a
  else none

def Frame (img : Image) (rb : Nat) (mem : Memory) : Prop :=
  ∀ {pc n bs}, pc+n ≤ 4096 → read img pc n = some bs →
    LiveMap.fetch mem (rb+pc) n = some bs

def slot (ob : Nat) (right : Bool) := ob + if right then 8200 else 8192

def operand (i : Inputs) (ob : Nat) (right : Bool) :=
  ob + if right then i.d.q else 12284

def steps (app : Image) (i : Inputs) (right : Bool) (rb ob : Nat) (mem : Memory) :=
  let words := fun a => load mem a 8
  let data := fun a => load mem a 4
  RelayCPU.run app words (DataCPU.body (image i right) i.d.img rb ob words data)

/-- Register observations after each MOV, then RET. Neither target
address nor the predicted result is passed to the interpreter. -/
def Path (i : Inputs) (right : Bool) (rb ob : Nat) (mem : Memory) (pc x : Nat) :=
  ∀ app di ax r12 saved,
    let start := Cpu.live ⟨rb+pc,di,ax,r12,some saved⟩
    let run := steps app i right rb ob mem
    run 1 start = some (.live ⟨rb+(pc+7),di,slot ob right,r12,some saved⟩) ∧
    run 2 start = some (.live ⟨rb+(pc+10),di,operand i ob right,r12,some saved⟩) ∧
    run 3 start = some (.live ⟨rb+(pc+12),di,x,r12,some saved⟩) ∧
    run 4 start = some (.live ⟨saved,di,x,r12,none⟩)

def Call (i : Inputs) (right : Bool) (rb ob : Nat) (mem : Memory) (x : Nat) :=
  Frame (image i right) rb mem ∧ writable (image i right) 8184 8 = true ∧
  ∃ f, (reader i right).lib.symbols = [f] ∧
    f.key = ⟨TimedLookup.function right,TimedLookup.version⟩ ∧
    DataCPU.Left (image i right) f.value f.size 8184 ∧
    Path i right rb ob mem f.value x

variable {l t o : Raw} {i : Inputs} {right : Bool} {rb ob : Nat} {xs : List Event}

theorem Placed.region (h : Placed rb ob) : LifetimeOverlay.Region ob 16384 :=
  ⟨⟨h.2.1.2.1,by decide,by decide,by have := h.2.2.1; omega⟩,by decide⟩

theorem Placed.cpu (h : Placed rb ob) : DataCPU.Placed rb ob :=
  ⟨h.1,h.2.1,by have := h.2.2.2; omega⟩

theorem possible : Placed 0x500000 0x600000 := by
  unfold Placed DsoCall.Bias
  decide

private theorem plan (ok : Admitted l t o i) (ready : lookup i right = .ready)
    (loaded : Bool) (rb ob : Nat) :
    effects i right loaded rb ob =
      (if loaded then [] else relative ob i.d.q) ++ [glob right rb ob] := by
  rw [TimedLookup.effects_eq ok,ready]
  rfl

theorem frame (s : State UInt8) (r : Ref) (loaded : Bool) (xs : List Event)
    (ok : Admitted l t o i) (ready : lookup i right = .ready) (placed : Placed rb ob) :
    Frame (image i right) rb (memory i right loaded rb ob s r xs) := by
  have ordered : DataImage.Ordered (image i right) := by
    cases right
    · exact DataImage.ordinary ok.1
    · exact DataImage.ordinary ok.2.2.1
  intro pc n bs limit got
  obtain ⟨len,bytes,_⟩ := ordered.bytes got
  refine LiveMap.fetch_iff.mpr ⟨len,?_⟩
  intro j lt
  have inside : rb ≤ rb+pc+j ∧ rb+pc+j < rb+8192 := by omega
  have away : ∀ p ∈ effects i right loaded rb ob, ¬ DataPlan.Covers p (rb+pc+j) := by
    have sep := placed.2.2.2
    rw [plan ok ready]
    intro p hit
    cases loaded <;> simp [relative] at hit
    · rcases hit with rfl | rfl | rfl <;> simp [glob,DataPlan.Covers] <;> omega
    · subst p; simp [glob,DataPlan.Covers]; omega
  rw [memory,if_pos inside,DataPlan.frame _ away,show rb+pc+j-rb = pc+j by omega]
  exact bytes _ lt

theorem got (s : State UInt8) (r : Ref) (loaded : Bool) (xs : List Event)
    (ok : Admitted l t o i) (ready : lookup i right = .ready) (placed : Placed rb ob) :
    load (memory i right loaded rb ob s r xs) (rb+8184) 8 = some (slot ob right) := by
  let m := fun j => DataImage.byte (image i right) (j-rb)
  have installed :
      load (applyAll m (effects i right loaded rb ob)) (rb+8184) 8 = some (slot ob right) := by
    have fit : slot ob right < 2^64 := by
      have := placed.2.2.1
      unfold slot
      split <;> omega
    rw [plan ok ready]
    cases loaded <;> exact DataMemory.load_write _ _ fit
  refine Eq.trans (DataMemory.load_same ?_) installed
  intro j lt
  rw [memory,if_pos (show rb ≤ rb+8184+j ∧ rb+8184+j < rb+8192 by omega)]

private theorem provider (s : State UInt8) (r : Ref) (i : Inputs) (right loaded : Bool)
    (xs : List Event) (placed : Placed rb ob) (off n : Nat) (limit : off+n ≤ 16384) :
    load (memory i right loaded rb ob s r xs) (ob+off) n =
      load (peek (after s r ob i.d.q xs)) (ob+off) n := by
  apply DataMemory.load_same
  intro j lt
  have sep := placed.2.2.2
  rw [memory,if_neg (show ¬(rb ≤ ob+off+j ∧ ob+off+j < rb+8192) by omega),
    if_pos (show ob ≤ ob+off+j ∧ ob+off+j < ob+16384 by omega)]

theorem pointer (s : State UInt8) (r : Ref) (right loaded : Bool)
    (ok : Admitted l t o i) (placed : Placed rb ob) (only : patches xs = []) :
    load (memory i right loaded rb ob s r xs) (slot ob right) 8 =
      some (operand i ob right) := by
  obtain ⟨left,peer⟩ := TimedWords.pointers s r placed.region ok.addends.2
    (TimedWords.of_files only ob)
  rw [slot, provider s r i right loaded xs placed _ _ (by split <;> decide)]
  cases right
  · exact left
  · exact peer

theorem data_eq (s : State UInt8) (r : Ref) (right loaded : Bool)
    (ok : Admitted l t o i) (placed : Placed rb ob) (only : patches xs = []) :
    load (memory i right loaded rb ob s r xs) (operand i ob right) 4 =
      observe (after s r ob i.d.q xs) ob right := by
  have ptr := pointer s r right loaded ok placed only
  rw [slot,provider s r i right loaded xs placed _ _ (by split <;> decide)] at ptr
  have limit : (if right then i.d.q else 12284) + 4 ≤ 16384 := by
    have := ok.addends.2
    split <;> omega
  rw [observe,ptr]
  exact provider s r i right loaded xs placed _ _ limit

theorem Call.unique {mem : Memory} {x y : Nat}
    (u : Call i right rb ob mem x) (v : Call i right rb ob mem y) : x = y := by
  obtain ⟨_,_,f,hf,_,_,path⟩ := u
  obtain ⟨_,_,g,hg,_,_,path'⟩ := v
  cases List.cons.inj (hf.symm.trans hg) |>.1
  have a := (path i.left 0 0 0 0).2.2.2
  have b := (path' i.left 0 0 0 0).2.2.2
  cases Option.some.inj (a.symm.trans b)
  rfl

theorem execute (s : State UInt8) (r : Ref) (loaded : Bool)
    (ok : Admitted l t o i) (ready : lookup i right = .ready)
    (placed : Placed rb ob) (only : patches xs = []) :
    Call i right rb ob (memory i right loaded rb ob s r xs)
      (if right = false ∨ i.d.q = 12284 then word (s.files r.key) 8188
       else word (files s.files xs r.key) 8192) := by
  obtain ⟨sym,single,key,code⟩ := ok.code right
  have writes := (ok.tables right).got_bounds.2.2.2
  rw [(ok.fixed right).2.2.2.2.1] at writes
  refine ⟨frame s r loaded xs ok ready placed,writes,sym,single,key,code,?_⟩
  have value := data_eq s r right loaded ok placed only
  obtain ⟨a,b⟩ := TimedWords.reads s r placed.region ok.addends.2
    (TimedWords.of_files only ob)
  have returned : observe (after s r ob i.d.q xs) ob right =
      some (if right = false ∨ i.d.q = 12284 then word (s.files r.key) 8188
            else word (files s.files xs r.key) 8192) := by
    cases right
    · exact a
    · simpa using b
  intro app di ax r12 saved
  let mem := memory i right loaded rb ob s r xs
  exact DataCPU.load_path (app := app) (right := i.d.img)
    (words := fun a => load mem a 8) (data := fun a => load mem a 4)
    code placed.cpu (got s r loaded xs ok ready placed)
    (pointer s r right loaded ok placed only)
    (value.trans returned) di ax r12 saved

theorem execute_iff (s : State UInt8) (r : Ref) (loaded : Bool)
    (ok : Admitted l t o i) (ready : lookup i right = .ready)
    (placed : Placed rb ob) (only : patches xs = []) {v : Nat} :
    Call i right rb ob (memory i right loaded rb ob s r xs) v ↔
      observe (after s r ob i.d.q xs) ob right = some v := by
  have run := execute s r loaded ok ready placed only
  obtain ⟨a,b⟩ := TimedWords.reads s r placed.region ok.addends.2
    (TimedWords.of_files only ob)
  cases right
  · rw [a, Option.some.injEq]
    simp only [true_or, if_true] at run
    exact ⟨fun other => run.unique other, by rintro rfl; exact run⟩
  · rw [b, Option.some.injEq]
    simp only [Bool.true_eq_false, false_or] at run
    exact ⟨fun other => run.unique other, by rintro rfl; exact run⟩

/-- Project the timeline onto file writes, retaining their order. -/
def edits : List Event → List Event
  | [] => []
  | .file k j x :: rest => .file k j x :: edits rest
  | .patch _ :: rest => edits rest

theorem edits_only (xs : List Event) : patches (edits xs) = [] := by
  induction xs with
  | nil => rfl
  | cons e xs ih => cases e <;> exact ih

theorem edits_files (fs : LifetimeVM.Files UInt8) (xs : List Event) :
    files fs (edits xs) = files fs xs := by
  induction xs generalizing fs with
  | nil => rfl
  | cons e xs ih => cases e <;> exact ih _

private theorem uncut {a : Nat} (clean : LifetimePatches.Untouched a (patches xs)) :
    TimedPage.before a xs = xs := by
  induction xs with
  | nil => rfl
  | cons e xs ih =>
    cases e with
    | file k j x => exact congrArg (List.cons (.file k j x)) (ih clean)
    | patch p =>
      have head : LifetimePatches.Untouched a [p] := by
        intro q h
        cases List.mem_singleton.mp h
        exact clean _ (List.mem_cons_self ..)
      have tail : LifetimePatches.Untouched a (patches xs) :=
        fun _ hit => clean _ (List.mem_cons_of_mem _ hit)
      rw [TimedPage.before,if_pos head,ih tail]

/-- At a mapped provider byte, stores outside this page can be dropped
from a suffix, even with repeated file writes interleaved. The prefix
may already have detached or overwritten the byte. -/
theorem erase {s : State UInt8} {a k off : Nat} (initial : LifetimePage.Follows s a k off)
    (prior : List Event) (clean : LifetimePatches.Untouched a (patches xs)) :
    peek (TimedPage.run s (prior ++ xs)) a =
      peek (TimedPage.run s (prior ++ edits xs)) a := by
  have away : ∀ p ∈ patches xs, ¬ DataPlan.Covers p a := by
    intro p hit h
    unfold DataPlan.Covers at h
    exact clean p hit (a-p.addr) (by omega) (congrArg LifetimeVM.page (by omega))
  have only : LifetimePatches.Untouched a (patches (edits xs)) := by
    simp [edits_only,LifetimePatches.Untouched]
  have eq : files s.files (TimedPage.before a (prior ++ edits xs)) =
      files s.files (TimedPage.before a (prior ++ xs)) := by
    rw [TimedPage.before_append,TimedPage.before_append,uncut only,uncut clean]
    split
    · rw [TimedPage.files_append,TimedPage.files_append,edits_files]
    · rfl
  rw [TimedPage.byte initial,TimedPage.byte initial,eq,TimedPage.patches_append,
    TimedPage.patches_append,edits_only,List.append_nil,PhaseSchedule.append,
    DataPlan.frame _ away]

theorem projection (s : State UInt8) (r : Ref) (q : Nat) {a : Nat}
    (reg : LifetimeOverlay.Region ob 16384) (inside : ob ≤ a ∧ a < ob+16384)
    (out : TimedWords.Outside ob xs) :
    peek (TimedPage.run (LifetimeOverlay.Loaded s r ob 16384)
      ((relative ob q).map Event.patch ++ xs)) a =
    peek (after s r ob q (edits xs)) a := by
  apply erase (LifetimeOverlay.source reg inside s r)
  intro p hit j lt eq
  have mem := (LifetimePage.window reg.1 a).mpr inside
  rw [← eq] at mem
  have h := (LifetimePage.window reg.1 _).mp mem
  have outside := out p hit
  omega

/-- One schedule for the cold RELATIVEs and the reader's GLOB_DAT.
The latter may come after any number of provider file edits. -/
def combined (i : Inputs) (right : Bool) (rb ob : Nat) (s : State UInt8) (r : Ref)
    (xs : List Event) : Memory := fun a =>
  if rb ≤ a ∧ a < rb+8192 then
    applyAll (fun j => DataImage.byte (image i right) (j-rb))
      (relative ob i.d.q ++ patches xs) a
  else if ob ≤ a ∧ a < ob+16384 then
    peek (TimedPage.run (LifetimeOverlay.Loaded s r ob 16384)
      ((relative ob i.d.q).map Event.patch ++ xs)) a
  else none

theorem combined_eq (s : State UInt8) (r : Ref) (loaded : Bool)
    (ok : Admitted l t o i) (ready : lookup i right = .ready) (placed : Placed rb ob)
    (schedule : patches xs = [glob right rb ob]) :
    combined i right rb ob s r xs = memory i right loaded rb ob s r (edits xs) := by
  have sep := placed.2.2.2
  have other : TimedWords.Outside ob xs := by
    intro p h
    rw [schedule,List.mem_singleton] at h
    subst p
    simp only [glob]
    omega
  funext a
  rw [combined,memory]
  split
  · rename_i inReader
    rw [schedule,plan ok ready]
    cases loaded
    · rfl
    · have one : a < ob+8192 ∨ ob+8192+8 ≤ a := by omega
      have two : a < ob+8200 ∨ ob+8200+8 ≤ a := by omega
      simp only [relative,if_true,List.nil_append,List.cons_append,List.append,applyAll,
        DataMemory.write,if_pos one,if_pos two]
  · split
    · rename_i inOwner
      exact projection s r i.d.q placed.region inOwner other
    · rfl

theorem checked {ps : List Patch} {loaded : Bool} (s : State UInt8) (r : Ref)
    (opened : TimedLookup.inspect l t o right loaded rb ob = some (.ready,ps))
    (placed : Placed rb ob) (schedule : patches xs = [glob right rb ob]) :
    ∃ i, Admitted l t o i ∧ TimedLookup.Ordered i right loaded rb ob .ready ps ∧
      Call i right rb ob (combined i right rb ob s r xs)
        (if right = false ∨ i.d.q = 12284 then word (s.files r.key) 8188
         else word (files s.files xs r.key) 8192) := by
  obtain ⟨i,ok,order⟩ := TimedLookup.inspect_iff.mp opened
  have ready := ((TimedLookup.ordered_iff ok).mp order).1
  refine ⟨i,ok,order,?_⟩
  rw [combined_eq s r loaded ok ready placed schedule,← edits_files]
  exact execute s r loaded ok ready placed (edits_only xs)

end AbiLean.TimedReader
