/- SPDX-License-Identifier: Apache-2.0 -/
import PhaseRealized
import AbiLean.SealDomain

/-!
# Pinned RELRO geometry before and after placement

The zero-bias kernel checks read only the raw ELF bytes. A valid
placement then suffices for all five sites, including an optional
earlier provider. No address from a native receipt is required.
-/
namespace AbiLean.SealGuard
open SealDomain (Domain Pages page)
open OwnerPlacement (Bases Placed)
open OwnerPath (Search select)
open OwnerModel (Report)
open OwnerWitness (request dirs file choose deployments)
open AliasFiles (Base Data Primary Supplied)
open AliasWitness (host)
open LiveSpace (Site base lo)
open PhaseData (members image)
open GnuImage (Image Raw)
open RelayFiles (File)
open PageModel (Mode normal)

set_option maxHeartbeats 50000000
set_option maxRecDepth 60000

def atZero (raw : Raw) := SealRange.inspect ⟨raw,[],[],0⟩ 0

def hit : Option File → Bool
  | none => true
  | some f => atZero f.2 == some (4096,4096)

def extraOK (c : Option File) := PhaseGuard.extraOK c && hit c

theorem client : atZero host.app = some (0x401000,4096) ∧
    atZero host.left.2 = some (4096,4096) ∧ atZero host.right.2 = some (4096,4096) :=
  by decide +kernel

theorem every (j : OwnerWitness.Id) : extraOK (file j) = true := by
  refine Bool.and_eq_true_iff.mpr ⟨PhaseGuard.every j,?_⟩
  cases j <;> decide +kernel

theorem edge : extraOK (some LiveBoundary.file) = true :=
  Bool.and_eq_true_iff.mpr ⟨PhaseGuard.adjacent,by decide +kernel⟩

private theorem combine {cs : List (Option File)}
    (prior : cs.all PhaseGuard.extraOK = true) (guard : cs.all hit = true) :
    cs.all extraOK = true :=
  List.all_eq_true.mpr fun c m => Bool.and_eq_true_iff.mpr
    ⟨List.all_eq_true.mp prior c m,List.all_eq_true.mp guard c m⟩

theorem guarded : AliasWitness.cases.all extraOK = true :=
  combine PhaseGuard.guarded (by decide +kernel)

theorem edges : AliasEdges.cases.all extraOK = true :=
  combine PhaseGuard.edges (by decide +kernel)

set_option maxHeartbeats 2000000

variable {u : Base} {d : Data} {f : File} {extra : Option Data} {b : Bases}
  {z : Nat} {s : Search} {pre : Option File} {m : Mode} {r : Report}

private theorem leaf (ok : PageImage.Profile f.2 d.img) (checked : hit (some f) = true) :
    atZero d.img.raw = some (4096,4096) := by
  obtain ⟨_,_,_,_,_,_,_,eq,_⟩ := ok
  rw [eq]
  exact eq_of_beq checked

private theorem bias (placed : Placed b) (site : Site) :
    base b site % 4096 = 0 ∧ base b site < 2^63 := by
  obtain ⟨⟨⟨⟨_,a,l⟩,⟨_,c,r⟩,_⟩,⟨_,d,_⟩,o,_⟩,⟨_,f,_⟩,e,_⟩ := placed
  cases site with
  | app => exact ⟨rfl,show 0 < 2^63 by decide⟩
  | left => exact ⟨a,by simp only [base]; omega⟩
  | right => exact ⟨c,by simp only [base]; omega⟩
  | owner => exact ⟨d,by simp only [base]; omega⟩
  | extra => exact ⟨f,by simp only [base]; omega⟩

theorem pages (main : Primary host u) (lib : Supplied u f d)
    (first : hit (some f) = true)
    (prior : ∀ t, extra = some t → ∃ g, OwnerFiles.Preload u g t ∧ hit (some g) = true)
    (placed : Placed b) : Pages ⟨u,d,extra⟩ b := by
  intro site mem
  obtain ⟨align,fit⟩ := bias placed site
  apply SealRange.inspect_iff.mp
  apply SealRange.shift _ align fit
  change atZero (image ⟨u,d,extra⟩ site).raw = some (lo site + 4096,4096)
  obtain ⟨app,_,_,left,_,_,right,_⟩ := main
  cases site with
  | app => rw [image,app.raw_eq]; exact client.1
  | left => rw [image,left.raw_eq]; exact client.2.1
  | right => rw [image,right.raw_eq]; exact client.2.2
  | owner => exact leaf lib.1 first
  | extra =>
    cases extra with
    | none => simp [members] at mem
    | some t =>
      obtain ⟨_,ok,pass⟩ := prior t rfl
      exact leaf ok.1.1 pass

private theorem chosen {c : Option File} (main : Primary host u)
    (pick : OwnerPath.Chosen s u.need c) : select s request.need = c := by
  have eq := Option.some.inj ((OwnerFiles.demand_iff.mpr ⟨u,main,rfl⟩).symm.trans
    OwnerWitness.client)
  rw [← eq]
  exact OwnerPath.select_iff.mpr pick

theorem of_files (old : OwnerCertificate.Execution host s pre m b r)
    (placed : Placed b) (debug : z < 2^64)
    (first : extraOK (select s request.need) = true)
    (other : extraOK pre = true) :
    Domain host s pre b z := by
  obtain ⟨p,a⟩ := Bool.and_eq_true_iff.mp first
  obtain ⟨q,c⟩ := Bool.and_eq_true_iff.mp other
  obtain ⟨input,sel⟩ := PhaseRealized.guarded old placed debug p q
  refine ⟨input,sel,?_⟩
  cases sel with
  | absent => trivial
  | single main pick _ lib _ =>
    rw [chosen main pick] at a
    exact pages main lib a (by simp) placed
  | dual main pick loaded lib prior _ =>
    rw [chosen main pick] at a
    rw [loaded] at c
    exact pages main lib a (by rintro _ eq; cases eq; exact ⟨_,prior,c⟩) placed

theorem pinned (placed : Placed b) (debug : z < 2^64)
    {a l t : OwnerWitness.Id}
    (old : OwnerCertificate.Execution host (dirs a l) (file t) m b r) :
    Domain host (dirs a l) (file t) b z :=
  of_files old placed debug (by rw [choose]; exact every _) (every _)

theorem deployment (placed : Placed b) (debug : z < 2^64)
    {a l t : OwnerWitness.Id} {rs : List Report} (mem : (a,l,t,rs) ∈ deployments) :
    Domain host (dirs a l) (file t) b z := by
  have runs := OwnerWitness.all_runs placed mem
  cases rs with
  | nil => exact False.elim runs
  | cons r rs => exact pinned (m := normal) (r := r) placed debug runs.1

theorem adjacent (placed : Placed b) (debug : z < 2^64) (late : Option File) :
    Domain host (LiveRealized.boundary late) none b z := by
  have old := LiveRealized.adjacent placed LiveInstall.normal late normal
  apply of_files ((LiveCertificate.snapshot placed old.1).mp old) placed debug _ rfl
  have pick : select (LiveRealized.boundary late) request.need = some LiveBoundary.file :=
    OwnerPath.two_first rfl late
  rw [pick]
  exact edge

#print axioms pages
#print axioms deployment
#print axioms adjacent
#print axioms guarded
#print axioms edges
end AbiLean.SealGuard
