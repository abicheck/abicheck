/- SPDX-License-Identifier: Apache-2.0 -/
import LiveBoundary
import AliasEdges
import AbiLean.DataPrefix
import AbiLean.PhaseFrame

/-!
# Initialization checks on the pinned ELF files

One closed check per image suffices. The loader can choose any legal
placement and any 64-bit debugger address after the files are checked.
The cut argument also covers payload edits with unchanged metadata.
-/
namespace AbiLean.PhaseGuard
open PhaseData (Inputs members image)
open LiveSpace (Site)
open AliasFiles (Primary Supplied Host Base Data)
open AliasWitness (host)
open OwnerFiles (Preload)
open OwnerPlacement (Bases Placed)
open RelayFiles (File)
open GnuImage (Image Raw)
set_option maxHeartbeats 50000000
set_option maxRecDepth 60000

def small (i : Image) :=
  i.tags.all fun t => decide (t.2 < 2^63 ∧ (t.1 = 21 → t.2 = 0))

private def test (seg : Option GnuImage.Segment) (ws : List LiveSlices.Window) (lo hi cap : Nat)
    (slots : List Nat) :=
  match seg with
  | none => false
  | some d =>
    ((LiveSlices.Window.mk d.va d.filesz :: ws).all fun w =>
      decide (lo ≤ w.start ∧ w.start+w.size ≤ hi) &&
        slots.all fun y => decide (w.start+w.size ≤ y ∨ y+8 ≤ w.start)) &&
    decide (d.va+d.filesz ≤ cap) &&
    ws.all fun w => decide (w.start+w.size ≤ d.va ∨ d.va+d.filesz ≤ w.start)

def fixed (u : Base) :=
  (test (LiveTags.segment u.app) (LiveSlices.client u.app) 0x400000 0x402000 0x402000
    [u.frame.left.got,u.frame.right.got] && small u.app) &&
  (test (LiveTags.segment u.left) (LiveSlices.reader u.left) 0 8192 8192 [u.a.request.got] && small u.left) &&
  (test (LiveTags.segment u.right) (LiveSlices.reader u.right) 0 8192 8192 [u.b.request.got] && small u.right)

def data (i : Image) :=
  test (LiveTags.segment i) (LiveSlices.owner i) 0 16384 8192 [8192,8200] && small i

def fileOK (f : File) := (PageImage.parse f.2).any data

def extraOK : Option File → Bool
  | none => true
  | some f => fileOK f

theorem client : (AliasFiles.parseBase host).any fixed = true := by decide +kernel

theorem every (j : OwnerWitness.Id) : extraOK (OwnerWitness.file j) = true := by
  cases j <;> decide +kernel

theorem adjacent : fileOK LiveBoundary.file = true := by decide +kernel

theorem guarded : AliasWitness.cases.all extraOK = true := by decide +kernel

theorem edges : AliasEdges.cases.all extraOK = true := by decide +kernel

set_option maxHeartbeats 450000

variable {u : Base} {d t : Data} {extra : Option Data} {f g : File} {i : Image}
  {b : Bases} {z cut : Nat}

theorem data_stable {raw : Raw} (old : PageImage.Profile i.raw i)
    (same : DataPrefix.Same i.raw raw cut) (front : 4096 ≤ cut) :
    data {i with raw} = data i := by
  have eq := same.headers front old.1
  exact congrArg (fun headers =>
    test (GnuImage.select headers 2).head? (LiveSlices.owner i) 0 16384 8192 [8192,8200] &&
      small i) eq

private theorem fits {s : Site} (safe : small i = true) (placed : Placed b)
    (debug : z < 2^64) :
    PhaseTags.Fits i (LiveSpace.base b s) (PhaseFrame.debug z s) := by
  have lo : LiveSpace.base b s < 2^63 := by
    obtain ⟨⟨⟨⟨_,_,l⟩,⟨_,_,r⟩,_⟩,_,o,_⟩,_,e,_⟩ := placed
    cases s <;> simp only [LiveSpace.base] <;> omega
  have db : (PhaseFrame.debug z s).all (fun v => decide (v < 2^64)) = true := by
    cases s <;> simp [PhaseFrame.debug,debug]
  intro r hr
  have ok := of_decide_eq_true (List.all_eq_true.mp safe r hr)
  refine ⟨fun a _ => ok.2 a,?_⟩
  unfold PhaseTags.value
  split
  · split
    · rfl
    · exact db
  · split
    · have := ok.1
      simp only [Option.all_some,decide_eq_true_eq]
      omega
    · rfl

private theorem leaf (known : OwnerFiles.Leaf f d) (ok : fileOK f = true) :
    data d.img = true := by
  simpa only [fileOK,(PageImage.parse_iff _ _).mpr known.1,Option.any_some] using ok

private def passed (x : Inputs) (s : Site) :=
  PhaseFrame.layout x s && small (image x s)

private theorem fixed_pass (x : Inputs) :
    fixed x.u = (passed x .app && passed x .left && passed x .right) := rfl

private theorem fixed_of {h : Host} (base : Primary h u)
    (pass : (AliasFiles.parseBase h).any fixed = true) : fixed u = true := by
  rwa [AliasFiles.parseBase_iff.mpr base,Option.any_some] at pass

private theorem all_pass (base : Primary host u) (file : Supplied u f d)
    (safe : fileOK f = true)
    (prior : ∀ t, extra = some t → ∃ g, Preload u g t ∧ fileOK g = true) :
    ∀ s ∈ members ⟨u,d,extra⟩, passed ⟨u,d,extra⟩ s = true := by
  let x : Inputs := ⟨u,d,extra⟩
  have fixedOK : fixed x.u = true := fixed_of base client
  rw [fixed_pass] at fixedOK
  simp only [Bool.and_eq_true] at fixedOK
  intro s mem
  cases s with
  | app => exact fixedOK.1.1
  | left => exact fixedOK.1.2
  | right => exact fixedOK.2
  | owner => exact leaf (OwnerFiles.leaf file) safe
  | extra =>
    cases extra with
    | none => simp [members] at mem
    | some t =>
      obtain ⟨_,ok,hit⟩ := prior t rfl
      exact leaf ok.1 hit

theorem accepted (base : Primary host u) (file : Supplied u f d)
    (safe : fileOK f = true)
    (prior : ∀ t, extra = some t → ∃ g, Preload u g t ∧ fileOK g = true)
    (placed : Placed b) (debug : z < 2^64) :
    PhaseFrame.guard ⟨u,d,extra⟩ b z = true := by
  apply List.all_eq_true.mpr
  intro s mem
  obtain ⟨layout,bounded⟩ := Bool.and_eq_true_iff.mp (all_pass base file safe prior s mem)
  exact Bool.and_eq_true_iff.mpr ⟨layout,decide_eq_true (fits bounded placed debug)⟩

theorem single (base : Primary host u) (file : Supplied u f d) (safe : fileOK f = true)
    (placed : Placed b) (debug : z < 2^64) :
    PhaseFrame.guard ⟨u,d,none⟩ b z = true :=
  accepted base file safe (by simp) placed debug

theorem dual (base : Primary host u) (file : Supplied u f d) (pre : Preload u g t)
    (safe : fileOK f = true) (other : fileOK g = true) (placed : Placed b) (debug : z < 2^64) :
    PhaseFrame.guard ⟨u,d,some t⟩ b z = true :=
  accepted base file safe (by rintro _ eq; cases eq; exact ⟨g,pre,other⟩) placed debug

#print axioms accepted
#print axioms every
#print axioms adjacent
#print axioms guarded
#print axioms edges
end AbiLean.PhaseGuard
