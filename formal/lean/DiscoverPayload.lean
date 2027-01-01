/- SPDX-License-Identifier: Apache-2.0 -/
import DiscoverAmbiguity

/-!
# Exactly how many pairs can explain the same successful evidence?

For this provider the two 32-bit reads are disjoint. The diagnostic
verifier compares the syscall argument modulo 256. Separately consider
the additional constraint that the complete 32-bit argument equals 123.
Editing two file ranges suffices to realize every compatible pair.
-/
namespace AbiLean.DiscoverPayload
open DiscoverAmbiguity (Ready old report path Runs)
open AliasWitness (host)
open AliasFiles (Base Data Supplied)
open OwnerPlacement (Bases Placed)
open DiscoverFormat (Context)
open DiscoverImages (Shape)
open DiscoverPlan (plan)
open DiscoverCheck (verify)
open DiscoverTranscript (Evidence)
open RelayFiles (File)
open PageModel (normal)
set_option maxRecDepth 60000
set_option maxHeartbeats 3000000

def Compatible (x y : Nat) := x < 2^32 ∧ y < 2^32 ∧ (16*x+y)%256 = 123

def edit (f : File) (x y : Nat) : File := (f.1,AliasEdit.put f.2 8188 8192 x y)

variable {l : Shape} {u : Base} {d : Data} {f : File} {b : Bases} {z x y : Nat}
  {c : Context} {e : Evidence} {r : OwnerModel.Report}

theorem retained (f : File) (x y : Nat) (size : 8196 ≤ f.2.size) :
    DataPrefix.Same f.2 (edit f x y).2 4096 := by
  refine ⟨AliasEdit.size _ _ _ _ _,?_⟩
  intro off n fit
  apply List.ext_getElem?
  intro i
  rw [GnuImage.slice_eq,GnuImage.slice_eq,List.getElem?_take,List.getElem?_take,
    List.getElem?_drop,List.getElem?_drop]
  split
  · change (AliasEdit.put f.2 8188 8192 x y)[off+i]? = f.2[off+i]?
    exact AliasEdit.outside (by omega) (by omega) (by omega)
  · rfl

private theorem installed {a v : Nat} (bound : a+4 ≤ f.2.size)
    (hit : DataMemory.load (AliasBytes.place (fun j => f.2[j]?) 8188 4 8192 4 x y) a 4 = some v) :
    DataMemory.load (fun j => (edit f x y).2[j]?) a 4 = some v := by
  refine Eq.trans (DataMemory.load_same ?_) hit
  intro j lt
  have fit : a+j < f.2.size := by omega
  obtain ⟨_,ok⟩ := Option.ne_none_iff_exists'.mp (AliasBytes.present hit lt)
  simp [edit,AliasEdit.put,Array.getElem?_eq_getElem,Array.getElem_ofFn,fit,ok]

private theorem changed (ok : Compatible x y)
    (one : Ready l u d f 7 11) (room : AliasEdit.Room d 4096) :
    ∃ t, Ready l u t (edit f x y) x y := by
  obtain ⟨hx,hy,exit⟩ := ok
  have status : NeededMachine.result x y % 256 = 123 := by
    unfold NeededMachine.result NeededMachine.shifted
    omega
  obtain ⟨main,file,bound,p,q,safe,⟨geo,size,overlay⟩,_⟩ := one
  change l.size = 16384 at size
  have fit : 8196 ≤ f.2.size := by have := overlay.bounds.2.2.2; omega
  have same := retained f x y fit
  have eq : d.img.raw = f.2 := by
    obtain ⟨_,_,_,_,_,_,_,eq,_⟩ := file.1
    exact eq
  have same' : DataPrefix.Same d.img.raw (edit f x y).2 4096 := eq.symm ▸ same
  let t := {d with img := {d.img with raw := (edit f x y).2}}
  have ⟨front,dyn,_,_,_,_,_,_,seg,member,flags,a,b,_,_⟩ := room
  have oldProfile : PageImage.Profile d.img.raw d.img := eq.symm ▸ file.1
  have next : PageImage.Profile (edit f x y).2 t.img :=
    AliasEdit.profile oldProfile same' front (fun s h => of_decide_eq_true (List.all_eq_true.mp dyn s h))
  have nextFile : Supplied u (edit f x y) t :=
    ⟨next,AliasEdit.metadata file.2.1 room same',file.2.2⟩
  have ready := (AliasLink.binds_iff main nextFile).mpr ((AliasLink.binds_iff main file).mp bound)
  have keep := SealMinimum.stable file.1 oldProfile same' front next safe
  have ge := (DiscoverMap.stable file.1.1 same front).trans (DiscoverMap.decode_iff.mpr geo)
  refine ⟨t,main,nextFile,ready,p,q,keep,⟨DiscoverMap.decode_iff.mp ge,size,
    overlay.retain same front⟩,?_⟩
  rw [← status]
  refine .ran main rfl nextFile ready
    (.returned rfl (by intro i _; simp [PageModel.policy,normal]) ?_
      (by intro i _; simp [PageModel.policy,normal]) ?_)
  all_goals
    have addr : seg.va = seg.offset + 4096 := by
      obtain ⟨_,_,_,loads,⟨roFlag,_⟩,_,_,_,_,_,_,_,_,rwVA,_⟩ := overlay
      obtain ⟨_,_,_,_,found,_,_,_,pair,_⟩ := file.1
      rw [← found,loads] at pair
      rw [pair] at member
      simp only [List.mem_cons,List.not_mem_nil,or_false] at member
      change _ = 4 at roFlag
      rcases member with rfl | rfl
      · omega
      · exact rwVA
  · have cov : GnuImage.Covers (edit f x y).2 seg d.p 4 := by
      unfold GnuImage.Covers; rw [same'.size]; exact a
    apply AliasEdit.from_raw next member cov
    rw [show GnuImage.offsetOf seg d.p = 8188 by unfold GnuImage.offsetOf; have := a.1; omega]
    exact installed (by omega) (AliasBytes.place_left _ hx 8192 4 y)
  · have cov : GnuImage.Covers (edit f x y).2 seg d.q 4 := by
      unfold GnuImage.Covers; rw [same'.size]; exact b
    apply AliasEdit.from_raw next member cov
    rw [show GnuImage.offsetOf seg d.q = 8192 by unfold GnuImage.offsetOf; have := b.1; omega]
    have joint : AliasBytes.Joint 8188 4 8192 4 x y :=
      (AliasBytes.separate (.inl (by decide))).mpr ⟨hx,hy⟩
    exact installed fit (AliasBytes.place_right _ hy (AliasBytes.joint_iff.mp joint).2.2)

/-- Outside the two adjacent four-byte ranges even the raw arrays agree. -/
theorem untouched {k : Nat} (away : k < 8188 ∨ 8196 ≤ k) :
    (edit f x y).2[k]? = f.2[k]? := by
  by_cases inFile : k < f.2.size
  · exact AliasEdit.outside inFile (by omega) (by omega)
  · rw [Array.getElem?_eq_none_iff.mpr (Nat.le_of_not_lt inFile),Array.getElem?_eq_none_iff]
    change (AliasEdit.put f.2 8188 8192 x y).size ≤ k
    rw [AliasEdit.size]
    exact Nat.le_of_not_lt inFile

theorem collision (ok : Compatible x y) (valid : c.valid none = true)
    (placed : Placed b) (debug : z < 2^64) :
    Runs old 7 11 b z ∧ Runs (edit old x y) x y b z ∧
    c.names (path old) = c.names (path (edit old x y)) ∧
    (∃ p, plan c host (path old) none b = some p ∧
      plan c host (path (edit old x y)) none b = some p) ∧
    ∀ e, verify c host (path old) none b z e = some (report 7 11) ↔
      verify c host (path (edit old x y)) none b z e = some (report x y) := by
  obtain ⟨_,_,_,one,room⟩ := DiscoverAmbiguity.seed
  obtain ⟨_,two⟩ := changed ok one room
  exact ⟨one.runs placed debug,two.runs placed debug,DiscoverAmbiguity.common_names one two c,
    DiscoverAmbiguity.common_plan one two valid b,DiscoverAmbiguity.transfer one two valid placed debug⟩

/-- The upper bound holds for any deployment giving a successful report. -/
theorem necessary {s : OwnerPath.Search} {pre : Option File}
    (run : verify c host s pre b z e = some r)
    (returned : r.event = .returned x y 123) : Compatible x y := by
  have cert := (DiscoverCheck.verify_iff PhaseCheck.ordinary).mp run
  obtain ⟨placed,_,_,_,observed⟩ := cert.projection
  have legal := OwnerSources.valid placed ((OwnerCertificate.projection placed).mp observed)
  rw [returned] at legal
  obtain ⟨a,b,h⟩ := OwnerLoss.bounds legal
  unfold AliasExit.status at h
  exact ⟨a,b,by omega⟩

theorem verify_iff (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64)
    (pass : verify c host (path old) none b z e = some r) :
    verify c host (path (edit old x y)) none b z e = some (report x y) ↔ Compatible x y := by
  constructor
  · exact fun run => necessary run rfl
  · intro ok
    have baseline := (DiscoverAmbiguity.accepted valid placed debug pass).1
    rw [baseline] at pass
    exact ((collision ok valid placed debug).2.2.2.2 e).mp pass

/-- Compare either the process status byte or the entire 32-bit register
used by the client. Both arithmetic comparisons are modulo their width. -/
def modulus (full : Bool) : Nat := if full then 2^32 else 256

def count (full : Bool) : Nat := if full then 2^32 else 2^56

def Fits (full : Bool) (x y : Nat) :=
  x < 2^32 ∧ y < 2^32 ∧ (16*x+y) % modulus full = 123

theorem matches_iff (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64)
    (pass : verify c host (path old) none b z e = some r) (full : Bool) :
    (verify c host (path (edit old x y)) none b z e = some (report x y) ∧
      (full = true → NeededMachine.result x y = 123)) ↔ Fits full x y := by
  rw [verify_iff valid placed debug pass]
  cases full <;> simp [Compatible,Fits,modulus,NeededMachine.result,NeededMachine.shifted] <;> omega

/-- The low 32 bits of the index choose the first word. The remaining
bits choose the unconstrained high bytes of the second word. -/
def pair (full : Bool) (i : Fin (count full)) : Nat × Nat :=
  let a := i.val % 2^32
  let m := modulus full
  (a, i.val / 2^32 * m + (m + 123 - (16*a)%m)%m)

def index (full : Bool) (x y : Nat) := y / modulus full * 2^32 + x

theorem pair_iff (full : Bool) (i : Fin (count full)) :
    pair full i = (x,y) ↔ Fits full x y ∧ i.val = index full x y := by
  have bound := i.isLt
  cases full <;> simp [pair,index,Fits,modulus,count] at * <;> omega

theorem valid_pair (full : Bool) (i : Fin (count full)) :
    Fits full (pair full i).1 (pair full i).2 :=
  ((pair_iff (x := (pair full i).1) (y := (pair full i).2) full i).mp rfl).1

theorem unique (full : Bool) {i j : Fin (count full)}
    (eq : pair full i = pair full j) : i = j := by
  have a := ((pair_iff (x := (pair full j).1) (y := (pair full j).2) full i).mp eq).2
  have b := ((pair_iff (x := (pair full j).1) (y := (pair full j).2) full j).mp rfl).2
  exact Fin.ext (a.trans b.symm)

theorem onto (full : Bool) (ok : Fits full x y) : ∃ i, pair full i = (x,y) := by
  have bound : index full x y < count full := by
    cases full <;> simp [Fits,index,count,modulus] at * <;> omega
  exact ⟨⟨_,bound⟩,(pair_iff _ _).mpr ⟨ok,rfl⟩⟩

/-- For any accepted baseline evidence this is a one-to-one enumeration of
all successful pairs explained by the edits, with either exit criterion. -/
theorem exact_count (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64)
    (pass : verify c host (path old) none b z e = some r) (full : Bool) :
    (∀ i j, pair full i = pair full j → i = j) ∧
    ∀ a w, (verify c host (path (edit old a w)) none b z e = some (report a w) ∧
      (full = true → NeededMachine.result a w = 123)) ↔ ∃ i, pair full i = (a,w) := by
  refine ⟨fun _ _ h => unique full h,?_⟩
  intro a w
  rw [matches_iff valid placed debug pass full]
  constructor
  · exact onto full
  · rintro ⟨i,eq⟩
    exact ((pair_iff full i).mp eq).1

theorem sizes : count false = 2^56 ∧ count true = 2^32 := ⟨rfl,rfl⟩

#print axioms matches_iff
#print axioms exact_count
#print axioms collision

end AbiLean.DiscoverPayload
