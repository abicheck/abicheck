/- SPDX-License-Identifier: Apache-2.0 -/
import DiscoverPayload

/-!
# Additional measurement for a fixed accepted diagnostic trace

A measurement is any deterministic function of the chosen raw file into a
finite alphabet. The decoder has the same baseline evidence in every case.
Restricting to the two disjoint word edits already forces the lower bound.
On this family reading four or seven little-endian bytes attains it.
-/
namespace AbiLean.DiscoverBits
open DiscoverPayload (Fits count modulus index edit pair pair_iff onto)
open DiscoverAmbiguity (old path report)
open RelayFiles (File)
open DataMemory (load)
set_option maxRecDepth 60000

variable {full : Bool} {x y n : Nat}

def Recovers (full : Bool) (meter : File → Fin n) (decode : Fin n → Nat × Nat) :=
  ∀ x y, Fits full x y → decode (meter (edit old x y)) = (x,y)

/-- Switch from the arithmetic family to accepted reports with the
same evidence. The extra comparison is optional for the status-only case. -/
theorem trace_iff {c : DiscoverFormat.Context} {b : OwnerPlacement.Bases}
    {z : Nat} {e : DiscoverTranscript.Evidence} {r : OwnerModel.Report}
    (valid : c.valid none = true) (placed : OwnerPlacement.Placed b) (debug : z < 2^64)
    (pass : DiscoverCheck.verify c AliasWitness.host (path old) none b z e = some r)
    (meter : File → Fin n) (decode : Fin n → Nat × Nat) :
    Recovers full meter decode ↔ ∀ x y,
      (DiscoverCheck.verify c AliasWitness.host (path (edit old x y)) none b z e = some (report x y) ∧
       (full = true → NeededMachine.result x y = 123)) →
      decode (meter (edit old x y)) = (x,y) := by
  simp only [Recovers,DiscoverPayload.matches_iff valid placed debug pass full]

/-- Even a meter inspecting the entire file needs this many outputs. -/
theorem lower {meter : File → Fin n} {decode : Fin n → Nat × Nat}
    (ok : Recovers full meter decode) : count full ≤ n := by
  let readIndex := fun j : Nat =>
    if h : j < n then
      let p := decode ⟨j,h⟩
      index full p.1 p.2
    else 0
  have cover : ∀ j ∈ List.range (count full), j ∈ (List.range n).map readIndex := by
    intro j mem
    let i : Fin (count full) := ⟨j,List.mem_range.mp mem⟩
    let p := pair full i
    have spec := (pair_iff (x := p.1) (y := p.2) full i).mp rfl
    let code := meter (edit old p.1 p.2)
    refine List.mem_map.mpr ⟨code.val,List.mem_range.mpr code.isLt,?_⟩
    have exactPair : decode code = p := ok _ _ spec.1
    simp only [readIndex,dif_pos code.isLt,Fin.eta,exactPair]
    exact spec.2.symm
  simpa using FiniteViews.cardinality (List.nodup_range _) cover

private theorem room : 8196 ≤ old.2.size := by
  obtain ⟨l,_,_,one,_⟩ := DiscoverAmbiguity.seed
  obtain ⟨_,size,overlay⟩ := one.shape
  change l.size = 16384 at size
  have := overlay.bounds.2.2.2
  omega

def bytes (f : File) : DataMemory.Memory := fun i => f.2[i]?

private theorem installed {a v : Nat} (bound : a+4 ≤ 8196)
    (hit : load (AliasBytes.place (bytes old) 8188 4 8192 4 x y) a 4 = some v) :
    load (bytes (edit old x y)) a 4 = some v := by
  refine Eq.trans (DataMemory.load_same ?_) hit
  intro j lt
  have fit : a+j < old.2.size := by have := room; omega
  obtain ⟨_,ok⟩ := Option.ne_none_iff_exists'.mp (AliasBytes.present hit lt)
  unfold bytes at ok ⊢
  simp [bytes,edit,AliasEdit.put,Array.getElem?_eq_getElem,Array.getElem_ofFn,fit,ok]

theorem words (hx : x < 2^32) (hy : y < 2^32) :
    load (bytes (edit old x y)) 8188 4 = some x ∧
    load (bytes (edit old x y)) 8192 4 = some y := by
  have joint : AliasBytes.Joint 8188 4 8192 4 x y :=
    (AliasBytes.separate (.inl (by decide))).mpr ⟨hx,hy⟩
  exact ⟨installed (by decide) (AliasBytes.place_left _ hx 8192 4 y),
    installed (by decide) (AliasBytes.place_right _ hy (AliasBytes.joint_iff.mp joint).2.2)⟩

theorem high (hx : x < 2^32) (hy : y < 2^32) :
    load (bytes (edit old x y)) 8193 3 = some (y/256) := by
  apply AliasBytes.from_bytes (by omega)
  intro i lt
  rw [show 8193+i = 8192+(i+1) by omega,AliasBytes.byte_at (words hx hy).2 (by omega),
    DataMemory.encode,List.getElem?_cons_succ]

private theorem positive (full : Bool) : 0 < count full := by cases full <;> decide

/-- Record the first word. Only the status case also needs bytes 1 to 3
of the second word. The default handles files outside the edit family. -/
def meter (full : Bool) (f : File) : Fin (count full) :=
  let x := (load (bytes f) 8188 4).getD 0
  let h := if full then 0 else (load (bytes f) 8193 3).getD 0
  ⟨(h*2^32+x) % count full,Nat.mod_lt _ (positive full)⟩

theorem measured (ok : Fits full x y) :
    (meter full (edit old x y)).val = index full x y := by
  have eq := words ok.1 ok.2.1
  have hi := high ok.1 ok.2.1
  obtain ⟨hx,hy,_⟩ := ok
  cases full <;> simp [meter,index,modulus,count,eq.1,hi] <;> omega

theorem sufficient (full : Bool) : Recovers full (meter full) (pair full) := by
  intro x y ok
  exact (pair_iff full _).mpr ⟨ok,measured ok⟩

/-- With the full register, the four bytes of the first read alone
recover both results. -/
theorem first (ok : Fits true x y) :
    load (bytes (edit old x y)) 8188 4 = some x ∧
    pair true ⟨x,ok.1⟩ = (x,y) := by
  refine ⟨(words ok.1 ok.2.1).1,(pair_iff true _).mpr ⟨ok,?_⟩⟩
  simp [index,modulus,Nat.div_eq_of_lt ok.2.1]

def Possible (full : Bool) (n : Nat) :=
  ∃ (measure : File → Fin n) (decode : Fin n → Nat × Nat), Recovers full measure decode

theorem possible_iff : Possible full n ↔ count full ≤ n := by
  constructor
  · rintro ⟨_,_,ok⟩
    exact lower ok
  · intro bound
    refine ⟨fun f => (meter full f).castLE bound,
      fun j => pair full ⟨j.val % count full,Nat.mod_lt _ (positive full)⟩,?_⟩
    intro x y ok
    have inv : (⟨(meter full (edit old x y)).val % count full,Nat.mod_lt _ (positive full)⟩ :
        Fin (count full)) = meter full (edit old x y) :=
      Fin.ext (Nat.mod_eq_of_lt (meter full (edit old x y)).isLt)
    exact (congrArg (pair full) inv).trans (sufficient full _ _ ok)

theorem bits_iff (full : Bool) (k : Nat) :
    Possible full (2^k) ↔ (if full then 32 else 56) ≤ k := by
  rw [possible_iff]
  cases full
  · exact Nat.pow_le_pow_iff_right (a := 2) (n := 56) (m := k) (by decide)
  · exact Nat.pow_le_pow_iff_right (a := 2) (n := 32) (m := k) (by decide)

#print axioms bits_iff
#print axioms first
#print axioms trace_iff

end AbiLean.DiscoverBits
