/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerSources

/-!
# Losing either the returned pair or the exit byte

A single open-page report for the new search path includes the route.
Reconstruct the requested mode, then check a local diagnosis using the
existing pair or exit catalog. The two executions may use different
hosts, search orders, preloads, modes and load addresses. These contracts
observe the returned values or status, irrespective of the route.
-/
namespace AbiLean.OwnerLoss
open AliasFiles (Host)
open AliasModel (Event success)
open OwnerCertificate (Execution Domain)
open OwnerPlacement (Placed Bases)
open OwnerPath (Search)
open OwnerModel (Report)
open OwnerSources (Valid)
open PageModel (Mode normal)
open RelayFiles (File)
open DataMemory (encode)
open DataBytes (Digit)

def predict (h : Host) (s : Search) (pre : Option File) (m : Mode) :=
  OwnerProbes.predict (OwnerSearch.inspect h s pre normal) m

def Witness (h : Host) (s : Search) (pre : Option File) (m : Mode)
    (x y : Nat) (k : AliasContract.Cause) : Prop :=
  (predict h s pre m).any (fun r => decide (AliasContract.At x y r.event k)) = true

def ExitWitness (h : Host) (s : Search) (pre : Option File) (m : Mode)
    (x y : Nat) (k : AliasExit.Cause) : Prop :=
  (predict h s pre m).any (fun r => decide (AliasExit.At x y r.event k)) = true

instance (h s pre m x y k) : Decidable (Witness h s pre m x y k) := by
  unfold Witness
  infer_instance

instance (h s pre m x y k) : Decidable (ExitWitness h s pre m x y k) := by
  unfold ExitWitness
  infer_instance

variable {h h' : Host} {s t : Search} {pre post : Option File} {before m : Mode}
  {a b : Bases} {r v : Report} {e : Event} {x y z w status : Nat}

theorem predict_iff (placed : Placed b) :
    predict h s pre m = some r ↔ Execution h s pre m b r := by
  rw [← OwnerCertificate.projection placed,
    OwnerProbes.reconstruct (OwnerProbes.classify_path h s pre)]
  rfl

theorem witness_iff (placed : Placed b) (run : Execution h s pre m b r)
    {k : AliasContract.Cause} :
    Witness h s pre m x y k ↔ AliasContract.At x y r.event k := by
  simp [Witness,(predict_iff placed).mpr run]

theorem exit_witness_iff (placed : Placed b) (run : Execution h s pre m b r)
    {k : AliasExit.Cause} :
    ExitWitness h s pre m x y k ↔ AliasExit.At x y r.event k := by
  simp [ExitWitness,(predict_iff placed).mpr run]

/-- The bounds are needed because a digit test sees only four bytes. -/
theorem digit (hx : x < 2^32) (hz : z < 2^32) (ne : x ≠ z) : ∃ i, Digit x z i := by
  have priorBytes (n : Nat) (bound : n ≤ 4) :
      (∀ i < n, (encode x 4)[i]? = (encode z 4)[i]?) ∨ ∃ i, Digit x z i := by
    induction n with
    | zero => exact .inl (by simp)
    | succ n ih =>
      rcases ih (by omega) with prior|hit
      · by_cases same : (encode x 4)[n]? = (encode z 4)[n]?
        · left
          intro i lt
          rcases Nat.lt_or_eq_of_le (Nat.le_of_lt_succ lt) with earlier|rfl
          · exact prior _ earlier
          · exact same
        · exact .inr ⟨⟨n,bound⟩,fun i => prior i.val,same⟩
      · exact .inr hit
  rcases priorBytes 4 (Nat.le_refl _) with all|hit
  · have eq : encode x 4 = encode z 4 := by
      apply List.ext_getElem?
      intro i
      by_cases lt : i < 4
      · exact all _ lt
      · rw [List.getElem?_eq_none (by rw [DataMemory.encode_length]; omega),
          List.getElem?_eq_none (by rw [DataMemory.encode_length]; omega)]
    have dec := congrArg DsoLoad.littleEndian eq
    rw [DataMemory.encode_value (show x < 256^4 from hx),
      DataMemory.encode_value (show z < 256^4 from hz)] at dec
    exact False.elim (ne dec)
  · exact hit

theorem bounds (ok : Valid (.returned x y status)) :
    x < 2^32 ∧ y < 2^32 ∧ status = AliasExit.status x y := by
  cases ok with
  | reject bad => exact False.elim bad
  | returned _ _ hx hy => exact ⟨hx,hy,AliasExit.exit_eq _ _⟩

private theorem failed (ok : Valid e) (stop : ¬ ∃ z w s, e = .returned z w s) :
    (∃ k, AliasContract.At x y e k) ∧ (∃ k, AliasExit.At x y e k) := by
  cases ok with
  | reject bad =>
    cases e with
    | dependency => exact ⟨⟨.dependency,trivial⟩,⟨.dependency,trivial⟩⟩
    | version => exact ⟨⟨.version,trivial⟩,⟨.version,trivial⟩⟩
    | missingPeer => exact ⟨⟨.missingPeer,trivial⟩,⟨.missingPeer,trivial⟩⟩
    | missingSlot => exact ⟨⟨.missingSlot,trivial⟩,⟨.missingSlot,trivial⟩⟩
    | _ => exact False.elim bad
  | slot why => exact ⟨⟨.slot why,rfl,rfl,rfl,rfl⟩,⟨.slot why,rfl,rfl,rfl,rfl⟩⟩
  | first _ i why lt =>
    exact ⟨⟨.first ⟨i,lt⟩ why,rfl,rfl,rfl⟩,⟨.first ⟨i,lt⟩ why,rfl,rfl,rfl⟩⟩
  | second _ _ i why lt =>
    exact ⟨⟨.second ⟨i,lt⟩ why,rfl,rfl,rfl⟩,⟨.second ⟨i,lt⟩ why,rfl,rfl,rfl⟩⟩
  | returned => exact False.elim (stop ⟨_,_,_,rfl⟩)

theorem pair_event (old : Valid (.returned x y status)) (new : Valid e) :
    e ≠ .returned x y status ↔ ∃ k, AliasContract.At x y e k := by
  obtain ⟨hx,hy,hs⟩ := bounds old
  constructor
  · intro lost
    by_cases ret : ∃ z w s, e = .returned z w s
    · obtain ⟨z,w,s,rfl⟩ := ret
      obtain ⟨hz,hw,ht⟩ := bounds new
      by_cases eq : x = z
      · subst z
        have diff : y ≠ w := by
          rintro rfl
          exact lost (by rw [hs,ht])
        obtain ⟨i,changed⟩ := digit hy hw diff
        exact ⟨.fieldB i,rfl,changed⟩
      · obtain ⟨i,changed⟩ := digit hx hz eq
        exact ⟨.fieldA i,changed⟩
    · exact (failed (x := x) (y := y) new ret).1
  · rintro ⟨k,hit⟩ rfl
    cases k <;> simp [AliasContract.At,Digit] at hit

theorem exit_event (old : Valid (.returned x y status)) (new : Valid e) :
    (¬ ∃ z w, e = .returned z w status) ↔ ∃ k, AliasExit.At x y e k := by
  have hs := (bounds old).2.2
  constructor
  · intro lost
    by_cases ret : ∃ z w s, e = .returned z w s
    · obtain ⟨z,w,s,rfl⟩ := ret
      have ht := (bounds new).2.2
      refine ⟨.combined,?_⟩
      change AliasExit.status x y ≠ AliasExit.status z w
      exact fun eq => lost ⟨z,w,by rw [hs,ht,eq]⟩
    · exact (failed (x := x) (y := y) new ret).2
  · rintro ⟨k,hit⟩ ⟨z,w,rfl⟩
    cases k <;> first | exact False.elim hit | exact hit (hs.symm.trans (bounds new).2.2)

theorem unique (placed : Placed b) (run : Execution h s pre m b r)
    {k l : AliasContract.Cause} (wk : Witness h s pre m x y k)
    (wl : Witness h s pre m x y l) : k = l :=
  AliasContract.At.unique ((witness_iff placed run).mp wk) ((witness_iff placed run).mp wl)

theorem exit_unique (placed : Placed b) (run : Execution h s pre m b r)
    {k l : AliasExit.Cause} (wk : ExitWitness h s pre m x y k)
    (wl : ExitWitness h s pre m x y l) : k = l :=
  AliasExit.At.unique ((exit_witness_iff placed run).mp wk) ((exit_witness_iff placed run).mp wl)

/-- A loader failure or fault precedes the comparison of returned words.
The prior result on a second-call fault does not add a second diagnosis. -/
theorem pair_loss (p : Placed a) (q : Placed b) (old : Execution h s pre before a r)
    (returned : r.event = .returned x y status) (dom : Domain h' t post) :
    (¬ ∃ v, Execution h' t post m b v ∧ v.event = .returned x y status) ↔
      ∃ k ∈ AliasContract.catalog, Witness h' t post m x y k ∧
        ∀ l, Witness h' t post m x y l → k = l := by
  have prior := OwnerSources.valid p old
  rw [returned] at prior
  obtain ⟨v,run,only⟩ := (OwnerCertificate.coverage q m).mp dom
  have keeps : (∃ w, Execution h' t post m b w ∧ w.event = .returned x y status) ↔
      v.event = .returned x y status := by
    constructor
    · rintro ⟨w,hit,eq⟩
      exact (only w hit).symm ▸ eq
    · exact fun eq => ⟨_,run,eq⟩
  rw [keeps,← ne_eq,pair_event prior (OwnerSources.valid q run)]
  constructor
  · rintro ⟨k,hit⟩
    have wk := (witness_iff q run).mpr hit
    exact ⟨k,AliasContract.member k,wk,fun _ => unique q run wk⟩
  · rintro ⟨k,_,wk,_⟩
    exact ⟨k,(witness_iff q run).mp wk⟩

/-- The exit contract checks the combined low parts. Changes in the
individual contributions can cancel even when the pair is lost. -/
theorem exit_loss (p : Placed a) (q : Placed b) (old : Execution h s pre before a r)
    (returned : r.event = .returned x y status) (dom : Domain h' t post) :
    (¬ ∃ v z w, Execution h' t post m b v ∧ v.event = .returned z w status) ↔
      ∃ k ∈ AliasExit.catalog, ExitWitness h' t post m x y k ∧
        ∀ l, ExitWitness h' t post m x y l → k = l := by
  have prior := OwnerSources.valid p old
  rw [returned] at prior
  obtain ⟨v,run,only⟩ := (OwnerCertificate.coverage q m).mp dom
  have keeps : (∃ u z w, Execution h' t post m b u ∧ u.event = .returned z w status) ↔
      ∃ z w, v.event = .returned z w status := by
    constructor
    · rintro ⟨u,z,w,hit,eq⟩
      exact ⟨z,w,(only u hit).symm ▸ eq⟩
    · rintro ⟨z,w,eq⟩
      exact ⟨_,z,w,run,eq⟩
  rw [keeps,exit_event prior (OwnerSources.valid q run)]
  constructor
  · rintro ⟨k,hit⟩
    have wk := (exit_witness_iff q run).mpr hit
    exact ⟨k,AliasExit.member k,wk,fun _ => exit_unique q run wk⟩
  · rintro ⟨k,_,wk,_⟩
    exact ⟨k,(exit_witness_iff q run).mp wk⟩

theorem sizes :
    (AliasContract.catalog.length = 30 ∧ AliasContract.catalog.Nodup) ∧
    (AliasExit.catalog.length = 23 ∧ AliasExit.catalog.Nodup) :=
  ⟨AliasContract.size,AliasExit.size⟩

end AbiLean.OwnerLoss
