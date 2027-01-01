/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverImages
import AbiLean.PhaseCapture

/-!
# From discovered objects to pre-relocation memory

Use the files reached by search and preload, their observed layouts and
the two file mappings per DSO. At each load byte of every selected DSO
this agrees with the initial memory of the relocation machine. Padding
between segments and the separately launched executable are outside this
comparison. The byte equality persists under the same list of writes.
-/
namespace AbiLean.DiscoverMemory
open DiscoverImages (Images Fits Maps Shape)
open DiscoverFormat (need)
open AliasFiles (Host Base Primary)
open RelayFiles (File)
open OwnerPath (Search select)
open OwnerPlacement (Bases Placed)
open LiveSpace (Site base lo hi)
open PhaseData (Inputs members image initial)
open PhaseFiles (Selected)
open DataMemory (Memory)
open DataPlan (Patch applyAll)

def file (h : Host) (s : Search) (pre : Option File) : Site → Option File
  | .app => none
  | .left => some h.left
  | .right => some h.right
  | .owner => select s need
  | .extra => pre

def layout (ms : Maps) : Site → Option Shape
  | .app => none
  | .left => some ms.left
  | .right => some ms.right
  | .owner => ms.owner
  | .extra => ms.extra

def exec : Site → Bool
  | .left | .right => true
  | _ => false

private def siteAt (b : Bases) (addr : Nat) : Option Site :=
  [Site.left,.right,.owner,.extra].find? fun r =>
    decide (base b r + lo r ≤ addr ∧ addr < base b r + hi r)

/-- The search result, the explicit earlier file and the layout records
suffice to compute the initial DSO byte map without parsed phase inputs. -/
def memory (h : Host) (s : Search) (pre : Option File) (ms : Maps) (b : Bases) :
    Memory := fun addr => do
  let r ← siteAt b addr
  let f ← file h s pre r
  let m ← layout ms r
  DiscoverOverlay.byte f.2 (exec r) m.size (base b r) addr

variable {h : Host} {s : Search} {u : Base} {pre : Option File} {ms : Maps}
  {b : Bases} {z : Nat} {x : Inputs} {r : Site} {f : File} {m : Shape}
  {addr : Nat} {p : GnuImage.Segment} {mem : Memory}

private theorem identifies (placed : Placed b) (dso : r ≠ .app)
    (inside : addr < hi r) : siteAt b (base b r + addr) = some r := by
  have low : lo r = 0 := by cases r <;> first | rfl | contradiction
  have member : r ∈ [Site.left,.right,.owner,.extra] := by cases r <;> simp_all
  unfold siteAt
  cases hit : List.find? _ _ with
  | none => exact (List.find?_eq_none.mp hit r member (decide_eq_true (by omega))).elim
  | some t =>
    have point := List.find?_some hit
    have range : base b t + lo t ≤ base b r + addr ∧
        base b r + addr < base b t + hi t := of_decide_eq_true point
    by_cases eq : r = t
    · rw [eq]
    · have apart := LiveSpace.disjoint placed eq
      omega

private theorem fitted (images : Images h s pre ms) (chosen : file h s pre r = some f) :
    ∃ m, layout ms r = some m ∧ Fits f (exec r) m := by
  obtain ⟨left,right,⟨c,pick,owner⟩,extra⟩ := images
  cases r with
  | app => contradiction
  | left => cases chosen; exact ⟨_,rfl,left⟩
  | right => cases chosen; exact ⟨_,rfl,right⟩
  | owner =>
    rw [← OwnerPath.select_iff] at pick
    change select s need = some f at chosen
    rw [← pick,chosen] at owner
    cases eq : ms.owner with
    | none => rw [eq] at owner; contradiction
    | some m => rw [eq] at owner; exact ⟨m,eq,owner⟩
  | extra =>
    change pre = some f at chosen
    rw [chosen] at extra
    cases eq : ms.extra with
    | none => rw [eq] at extra; contradiction
    | some m => rw [eq] at extra; exact ⟨m,eq,extra⟩

private theorem inputs (primary : Primary h u) (names : SealNames.Matches u)
    (sel : Selected h s pre b z (some x)) (active : r ∈ members x) (dso : r ≠ .app) :
    ∃ f, file h s pre r = some f ∧ DiscoverMap.Profile f.2 (image x r) := by
  have spelling : u.need = need := names.2.2.1
  have readers (x : Inputs) (same : x.u = u) (reader : r = .left ∨ r = .right) :
      ∃ f, file h s pre r = some f ∧ DiscoverMap.Profile f.2 (image x r) := by
    obtain ⟨_,_,_,left,_,_,right,_⟩ := primary
    rcases reader with rfl | rfl
    · simp only [image,same]; exact ⟨_,rfl,.inl left⟩
    · simp only [image,same]; exact ⟨_,rfl,.inl right⟩
  cases sel with
  | single main pick plain data adm =>
    have eq := main.unique primary
    rw [← OwnerPath.select_iff,eq,spelling] at pick
    cases r with
    | app => contradiction
    | left => exact readers _ eq (.inl rfl)
    | right => exact readers _ eq (.inr rfl)
    | owner => exact ⟨_,pick,.inr data.1⟩
    | extra => simp [members] at active
  | dual main pick loaded data extra adm =>
    have eq := main.unique primary
    rw [← OwnerPath.select_iff,eq,spelling] at pick
    cases r with
    | app => contradiction
    | left => exact readers _ eq (.inl rfl)
    | right => exact readers _ eq (.inr rfl)
    | owner => exact ⟨_,pick,.inr data.1⟩
    | extra => exact ⟨_,loaded,.inr extra.1.1⟩

/-- A single descriptor couples the selected file to both the parsed
object and the mapping. The early object has a separate slot even if
its bytes happen to equal those found by the directory search. -/
theorem source (images : Images h s pre ms) (primary : Primary h u)
    (names : SealNames.Matches u) (sel : Selected h s pre b z (some x))
    (active : r ∈ members x) (dso : r ≠ .app) :
    ∃ f m, file h s pre r = some f ∧ layout ms r = some m ∧
      Fits f (exec r) m ∧ DiscoverMap.Profile f.2 (image x r) := by
  obtain ⟨f,pick,profile⟩ := inputs primary names sel active dso
  obtain ⟨m,found,ok⟩ := fitted images pick
  exact ⟨f,m,pick,found,ok,profile⟩

/-- Within the whole reserved span including padding, addresses select
the indicated mapping and have exactly one file-backed byte. -/
theorem mapped (placed : Placed b) (dso : r ≠ .app)
    (pick : file h s pre r = some f) (found : layout ms r = some m)
    (ok : Fits f (exec r) m) (inside : addr < m.size) :
    memory h s pre ms b (base b r+addr) =
      DiscoverOverlay.byte f.2 (exec r) m.size (base b r) (base b r+addr) ∧
    memory h s pre ms b (base b r+addr) ≠ none := by
  have span : m.size = hi r := by
    rw [ok.2.1]
    cases r <;> first | rfl | contradiction
  have index := identifies placed dso (addr := addr) (by omega)
  simp only [memory,index,bind,Option.some_bind,pick,found]
  exact ⟨trivial,(ok.2.2.span _ _).mpr (by omega)⟩

private theorem segment {i : GnuImage.Image} {raw : GnuImage.Raw}
    (parsed : DiscoverMap.Profile raw i) (hit : p ∈ i.loads) :
    i.raw = raw ∧ p ∈ GnuImage.select (GnuImage.headers raw) 1 := by
  rcases parsed with ⟨_,_,_,_,loads,_,_,eq,pair,_⟩ | ⟨_,_,_,_,loads,_,_,eq,pair,_⟩ <;>
    exact ⟨eq,by rwa [loads,← pair]⟩

private theorem extent {i : GnuImage.Image} (ok : Fits f (exec r) m)
    (pr : DiscoverMap.Profile f.2 i) (hit : p ∈ i.loads) :
    p.va + p.memsz ≤ m.size ∧ 0 < p.filesz ∧ p.filesz = p.memsz ∧
      p.offset + p.filesz ≤ i.raw.size := by
  obtain ⟨src,raw⟩ := segment pr hit
  obtain ⟨_,_,_,_,_,_,span⟩ := ok.1
  have same := ok.2.2.no_bss raw
  refine ⟨span.1 p raw,?_⟩
  obtain ⟨_,_,_,pair,a,c,_⟩ := ok.2.2
  rw [src]
  simp only [pair,List.mem_cons,List.not_mem_nil,or_false] at raw
  rcases raw with rfl | rfl <;> unfold GnuImage.Load at a c <;> omega

/-- Agreement is required on the whole PT_LOAD memory extent. -/
def Agreement (mem : Memory) (x : Inputs) (b : Bases) : Prop :=
  ∀ r ∈ members x, r ≠ .app → ∀ p ∈ (image x r).loads, ∀ k < p.memsz,
    mem (base b r+p.va+k) = initial x b (base b r+p.va+k)

theorem linked (images : Images h s pre ms) (primary : Primary h u)
    (names : SealNames.Matches u) (sel : Selected h s pre b z (some x))
    (placed : Placed b) : Agreement (memory h s pre ms b) x b := by
  intro r active dso p hit k lt
  obtain ⟨f,m,pick,found,ok,pr⟩ := source images primary names sel active dso
  obtain ⟨endAt,positive,same,fit⟩ := extent ok pr hit
  have point := (mapped placed dso pick found ok
    (show p.va+k < m.size by omega)).1
  rw [← Nat.add_assoc] at point
  have within : GnuImage.Covers (image x r).raw p p.va p.filesz :=
    ⟨Nat.le_refl _,by omega,Nat.le_refl _,fit⟩
  have valid := (sel.safe placed).valid
  have loc := (valid.tables active).1.1.locates hit within
  have read : ∃ bytes, GnuImage.read (image x r) p.va p.filesz = some bytes := by
    rw [GnuImage.read,loc]
    exact ⟨_,rfl⟩
  obtain ⟨bytes,read⟩ := read
  have bound : k < p.filesz := by omega
  exact point.trans ((LiveMap.Maps.byte (ok.2.2.maps pr (base b r)) read k bound).trans
    (LiveMap.Maps.byte (valid.mapped placed active) read k bound).symm)

/-- At a placed byte the mapping identifies both its original file
offset and its Linux protection bits before any later page sealing. -/
theorem projected (images : Images h s pre ms) (primary : Primary h u)
    (names : SealNames.Matches u) (sel : Selected h s pre b z (some x))
    (placed : Placed b) (active : r ∈ members x) (dso : r ≠ .app)
    (hit : p ∈ (image x r).loads) {k : Nat} (lt : k < p.memsz) :
    ∃ f m, file h s pre r = some f ∧ layout ms r = some m ∧
      DiscoverOverlay.resolve (exec r) m.size (base b r) (base b r+p.va+k) =
        some ⟨p.offset+k,DiscoverOverlay.prot p.flags⟩ ∧
      p.offset+k < f.2.size ∧
      DiscoverOverlay.byte f.2 (exec r) m.size (base b r) (base b r+p.va+k) =
        initial x b (base b r+p.va+k) ∧
      initial x b (base b r+p.va+k) = f.2[p.offset+k]? := by
  obtain ⟨f,m,pick,found,ok,pr⟩ := source images primary names sel active dso
  have raw := (segment pr hit).2
  have bound := (extent ok pr hit).1
  obtain ⟨point,value,fit⟩ := ok.2.2.projected raw
    (show p.va ≤ p.va+k by omega) (by omega) (base b r)
  simp only [GnuImage.offsetOf,Nat.add_sub_cancel_left,← Nat.add_assoc] at point value fit
  have eq := (mapped placed dso pick found ok (show p.va+k < m.size by omega)).1
  rw [← Nat.add_assoc] at eq
  have same := eq.symm.trans (linked images primary names sel placed r active dso p hit k lt)
  exact ⟨f,m,pick,found,point,fit,same,same.symm.trans value⟩

private theorem write_eq {left right : Memory} (eq : left addr = right addr)
    (ps : List Patch) : applyAll left ps addr = applyAll right ps addr := by
  induction ps generalizing left right with
  | nil => exact eq
  | cons head rest ih =>
    apply ih
    rw [DataMemory.write,DataMemory.write,eq]

/-- Works for any common prefix of the write schedule, without assuming
disjoint write destinations or a successful relocation. -/
theorem Agreement.after (ok : Agreement mem x b) (ps : List Patch)
    (active : r ∈ members x) (dso : r ≠ .app) (hit : p ∈ (image x r).loads)
    {k : Nat} (lt : k < p.memsz) :
    applyAll mem ps (base b r+p.va+k) = applyAll (initial x b) ps (base b r+p.va+k) :=
  write_eq (ok r active dso p hit k lt) ps

theorem Agreement.fetch (ok : Agreement mem x b) (ps : List Patch)
    (active : r ∈ members x) (dso : r ≠ .app) (hit : p ∈ (image x r).loads)
    {n : Nat} (lower : p.va ≤ addr) (upper : addr + n ≤ p.va+p.memsz) :
    LiveMap.fetch (applyAll mem ps) (base b r+addr) n =
      LiveMap.fetch (applyAll (initial x b) ps) (base b r+addr) n := by
  apply LiveMap.fetch_congr
  intro j lt
  rw [show base b r+addr+j = base b r+p.va+(addr+j-p.va) by omega]
  exact ok.after ps active dso hit (by omega)

/-- Each measured DSO segment in a passing capture is also a fetch
from the discovered mappings after exactly the recorded writes. -/
theorem captured (images : Images h s pre ms) (primary : Primary h u)
    (names : SealNames.Matches u) (sel : Selected h s pre b z (some x))
    (placed : Placed b) {t : PhaseMachine.Trace} {rows : List PhaseCapture.Snapshot}
    (check : PhaseCapture.check x b t rows = true)
    (active : r ∈ members x) (dso : r ≠ .app) (hit : p ∈ (image x r).loads) :
    ∃ row ∈ rows, row.site = r ∧ row.va = p.va ∧ row.bytes.length = p.memsz ∧
      LiveMap.fetch (applyAll (memory h s pre ms b) t.stores) (base b r+p.va) p.memsz =
        some row.bytes := by
  obtain ⟨_,_,_,_,ok,pr⟩ := source images primary names sel active dso
  obtain ⟨_,positive,same,_⟩ := extent ok pr hit
  obtain ⟨row,member,site,va,len,bytes⟩ :=
    PhaseCapture.segment check active hit (Nat.ne_of_gt positive)
  rw [same] at len bytes
  exact ⟨row,member,site,va,len,
    ((linked images primary names sel placed).fetch t.stores active dso hit
      (Nat.le_refl _) (Nat.le_refl _)).trans bytes⟩

end AbiLean.DiscoverMemory
