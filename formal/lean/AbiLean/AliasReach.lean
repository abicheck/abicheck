/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasExecution
import AbiLean.AliasEdit
import AbiLean.AliasModes
import AbiLean.AliasCount

/-!
# Exact reachability of pairs at fixed offsets

The necessary condition applies also to BSS and non-normal modes.
For sufficiency we need only one editable, linked data file. The
replacement can be chosen before the load addresses are known.
-/
namespace AbiLean.AliasReach
open AliasModel AliasFiles AliasLink AliasExecution
open PagePlacement (Placed)
open DataPlacement (Bases)
open PageModel (normal Mode policy)
open AliasBytes (Joint)
open RelayFiles (File)

def Located (h : Host) (c : Option File) (p q : Nat) :=
  ∃ u f d, Primary h u ∧ c = some f ∧ Supplied u f d ∧ d.p = p ∧ d.q = q

def Seed (h : Host) (p q : Nat) :=
  ∃ u f d cut, Primary h u ∧ Supplied u f d ∧ Bound u d ∧
    d.p = p ∧ d.q = q ∧ AliasEdit.editable f.2 cut = true

def certificate (c : Option File) (p q cut : Nat) :=
  c.any fun f => (PageImage.parse f.2).any fun i =>
    (AliasTables.ownerData i).any fun d => decide (d.p = p ∧ d.q = q ∧ AliasEdit.Room d cut)

def Realized (h : Host) (p q x y : Nat) :=
  ∃ c, Located h c p q ∧ ∀ b, Placed b → Runs h c normal b (success x y)

variable {h : Host} {c : Option File} {u : Base} {d : Data} {f : File}
  {m : Mode} {b : Bases} {p q x y s cut : Nat}

theorem certify (seen : Seen h c m (.returned x y s))
    (checked : certificate c p q cut = true) : Seed h p q := by
  cases seen with
  | ran base present file bound _ =>
    have provider := (AliasTables.owner_iff _ _).mpr ⟨rfl,file.2.1⟩
    simp [certificate,present,(PageImage.parse_iff _ _).mpr file.1,provider] at checked
    exact ⟨_,_,_,cut,base,file,bound,checked.1,checked.2.1,
      (AliasEdit.certified file).mpr checked.2.2⟩

theorem necessary (whereAt : Located h c p q) (seen : Seen h c m (.returned x y s)) :
    Joint p 4 q 4 x y ∧ s = NeededMachine.result x y % 256 := by
  obtain ⟨u,f,d,primary,rfl,supplied,rfl,rfl⟩ := whereAt
  cases seen with
  | ran base present file bound access =>
    cases primary.unique base
    cases Option.some.inj present
    cases supplied.unique file
    cases access with
    | returned _ _ a _ z => exact ⟨⟨_,a,z⟩,rfl⟩

theorem mandatory (whereAt : Located h c p q) (ok : Placed b)
    (run : Runs h c m b (.returned x y s)) :
    x < 2^32 ∧ y < 2^32 ∧ AliasBytes.Agree p 4 q 4 x y :=
  AliasBytes.words_iff.mp (necessary whereAt ((runs_iff ok).mp run).1).1

theorem Seed.realize (seed : Seed h p q) (joint : Joint p 4 q 4 x y) :
    Realized h p q x y := by
  obtain ⟨u,f,d,_,base,file,bound,rfl,rfl,cert⟩ := seed
  obtain ⟨g,t,ok,lib,slot,peer,a,b,left,right⟩ := AliasEdit.replace file cert joint
  have ready : Bound u t := by
    rw [binds_iff base ok,lib,slot,peer]
    exact (binds_iff base file).mp bound
  have seen : Seen h (some g) normal (success x y) :=
    .ran base rfl ok ready (.returned rfl (by intro i _; simp [policy,normal]) left
      (by intro i _; simp [policy,normal]) right)
  exact ⟨_,⟨_,_,_,base,rfl,ok,a,b⟩,fun _ placed => (runs_iff placed).mpr ⟨seen,id⟩⟩

theorem reachable_iff (seed : Seed h p q) :
    Realized h p q x y ↔ Joint p 4 q 4 x y := by
  refine ⟨?_,seed.realize⟩
  rintro ⟨_,whereAt,run⟩
  obtain ⟨b,ok⟩ := PagePlacement.possible
  exact (necessary whereAt ((runs_iff ok).mp (run b ok)).1).1

theorem catalog_iff (seed : Seed h p q) :
    (x,y) ∈ AliasCount.catalog p 4 q 4 ↔ Realized h p q x y :=
  AliasCount.mem_iff.trans (reachable_iff seed).symm

/-- Exact size of the set of possible pairs produced by raw replacements.
The lower bound applies also to lists with duplicates or extra pairs. -/
def Exact (h : Host) (p q n : Nat) :=
  (∃ pairs : List (Nat × Nat), pairs.Nodup ∧ pairs.length = n ∧
    ∀ x y, (x,y) ∈ pairs ↔ Realized h p q x y) ∧
  ∀ pairs : List (Nat × Nat), (∀ x y, Realized h p q x y → (x,y) ∈ pairs) → n ≤ pairs.length

theorem exact_count (seed : Seed h p q) :
    Exact h p q (2^(8 * (4 + min 4 (AliasCount.distance p q)))) := by
  refine ⟨⟨_,AliasCount.distinct p 4 q 4,AliasCount.word_count p q,
    fun _ _ => catalog_iff seed⟩,?_⟩
  intro pairs full
  rw [← AliasCount.word_count,AliasCount.length]
  exact AliasCount.lower (fun x y joint => full x y (seed.realize joint))

theorem diagonal (seed : Seed h p p) :
    Realized h p p x y ↔ x < 2^32 ∧ x = y :=
  (reachable_iff seed).trans AliasBytes.same

theorem independent (seed : Seed h p q) (apart : DataMemory.Apart p 4 q 4) :
    Realized h p q x y ↔ x < 2^32 ∧ y < 2^32 :=
  (reachable_iff seed).trans (AliasBytes.separate apart)



/-- The first value can be chosen freely even if the second window
overlaps it. The other value is taken from the same constructed map. -/
theorem free_first (p q : Nat) (fit : x < 2^32) : ∃ y, Joint p 4 q 4 x y := by
  let zero : DataMemory.Memory := fun _ => some 0
  let mem := AliasBytes.place zero p 4 q 0 x 0
  have a : DataMemory.load mem p 4 = some x := AliasBytes.place_left zero fit q 0 0
  have backed (i : Nat) (_ : i < 4) : mem (q+i) ≠ none := by
    by_cases hit : p ≤ q+i ∧ q+i < p+4
    · have known := AliasBytes.present (i := q+i-p) a (by omega)
      rwa [show p+(q+i-p) = q+i by omega] at known
    · rw [show mem (q+i) = zero (q+i) from
        AliasBytes.place_outside zero x 0 (p := p) (n := 4) (q := q) (m := 0)
          (by omega) (by omega)]
      exact Option.some_ne_none _
  obtain ⟨y,read⟩ := PageRead.load_exists backed
  exact ⟨y,mem,a,read⟩

theorem Seed.fault (seed : Seed h 12284 q) (touch : 12288 < q+4)
    (fit : x < 2^32) (r : PageRead.Denial) :
    ∃ c, Seen h c ⟨none,some r⟩
      (.second x 10 (q+(12288-q)) (12288-q) r) := by
  obtain ⟨y,joint⟩ := free_first 12284 q fit
  obtain ⟨c,⟨u,f,d,base,rfl,file,hp,hq⟩,run⟩ := seed.realize joint
  obtain ⟨b,ok⟩ := PagePlacement.possible
  have seen := ((runs_iff ok).mp (run b ok)).1
  cases seen with
  | ran primary present supplied link access =>
    cases base.unique primary
    cases Option.some.inj present
    cases file.unique supplied
    cases access with
    | returned _ _ left _ right =>
      have hit := AliasModes.access file left right (PageModel.Mode.mk none (some r))
      have after : ¬ q+4 ≤ 12288 := by omega
      refine ⟨_,.ran base rfl file link ?_⟩
      simpa [AliasModes.observation,AliasModes.operand,AliasModes.Clear,hp,hq,after] using hit

end AbiLean.AliasReach
