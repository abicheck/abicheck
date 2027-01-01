/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageModel
import AbiLean.DataBound

/-!
# Full diagnostic events for one fixed host

The PC is relative to the loaded function and the address is relative
to the data DSO. A fault retains both coordinates, the index of the
first denied byte and its reason. The bound is per host. Its derivation
does not require a host to realize every event.
-/
namespace AbiLean.PageBound
open DataFiles (Host Base Primary)
open PageModel (Mode Event Seen policy)
open PageRead (Denial)
open NeededMachine (result)

def Attained (h : Host) (e : Event) : Prop := ∃ c m, Seen h c m e

variable {h : Host} {e e' : Event} {es : List Event}
  {x y s x' y' s' pc addr k : Nat} {r : Denial}

private theorem load_bound {mem : DataMemory.Memory} {p n v : Nat}
    (val : DataMemory.load mem p n = some v) : v < 256^n := by
  induction n generalizing p v with
  | zero =>
    cases val
    decide
  | succ n ih =>
    rw [DataMemory.load] at val
    obtain ⟨b,_,tail⟩ := Option.bind_eq_some.mp val
    obtain ⟨w,ok,eq⟩ := Option.bind_eq_some.mp tail
    change some (b.toNat + 256*w) = some v at eq
    cases eq
    have high := ih ok
    have low : b.toNat < 256 := b.toNat_lt_size
    rw [Nat.pow_succ]
    omega

theorem returns (a : Attained h (.ran (.returned x y s))) :
    x < 2^32 ∧ s = result x y % 256 := by
  obtain ⟨_,_,obs⟩ := a
  cases obs with
  | ran _ _ _ _ access =>
    cases access with
    | returned _ _ left _ => exact ⟨load_bound left,rfl⟩

theorem word_lt (a : Attained h (.ran (.returned x y s))) : x < 2^32 :=
  (returns a).1

private theorem right (a : Attained h (.ran (.returned x y s))) :
    ∃ u : Base, Primary h u ∧ DataAgreement.Right u y := by
  obtain ⟨_,_,obs⟩ := a
  cases obs with
  | ran base _ _ _ access =>
    cases access with
    | returned _ _ _ val => exact ⟨_,base,val⟩

theorem fixed_second (a : Attained h (.ran (.returned x y s)))
    (b : Attained h (.ran (.returned x' y' s'))) : y = y' := by
  obtain ⟨_,ha,va⟩ := right a
  obtain ⟨_,hb,vb⟩ := right b
  cases ha.unique hb
  exact Option.some.inj (va.symm.trans vb)

private theorem denies {m : Mode} (openSlot : m.slot = none) :
    policy m 0 addr = some r ↔ 12288 ≤ addr ∧ addr < 16384 ∧ m.data = some r := by
  unfold policy
  simp only [Nat.zero_add,openSlot]
  split
  · next h => simp [show ¬ 12288 ≤ addr by omega]
  · split
    · next h => simp [h.1,h.2]
    · next h =>
      constructor
      · intro bad; cases bad
      · rintro ⟨lo,hi,_⟩
        exact False.elim (h ⟨lo,hi⟩)

theorem fault_cases (a : Attained h (.ran (.fault pc addr k r))) :
    (pc = 7 ∧ k = 0 ∧ 8192 ≤ addr ∧ addr ≤ 12280 ∧ addr % 8 = 0) ∨
    (pc = 10 ∧ k < 4 ∧
      ((k = 0 ∧ 12288 ≤ addr ∧ addr ≤ 16380) ∨ (0 < k ∧ addr = 12288))) := by
  obtain ⟨_,_,obs⟩ := a
  cases obs with
  | @ran u f d _ _ _ file _ access =>
    cases access with
    | slot =>
      obtain ⟨lo,hi,align⟩ := file.slot
      exact .inl ⟨rfl,rfl,lo,by omega,align⟩
    | operand opened first =>
      obtain ⟨lt,prior,denied⟩ := first
      obtain ⟨lo,hi,why⟩ := (denies opened).mp denied
      obtain ⟨_,bound⟩ := file.addend
      refine .inr ⟨rfl,lt,?_⟩
      by_cases early : k = 0
      · left; omega
      · have pos : 0 < k := by omega
        right
        refine ⟨pos,?_⟩
        apply Decidable.byContradiction
        intro other
        have prev := (denies opened (addr := d.info.addend+(k-1))).mpr
          ⟨by omega,by omega,why⟩
        exact Option.some_ne_none _ (prev.symm.trans (prior (k-1) (by omega)))

/-- The 512 slot locations are indexed by aligned word. For the operand,
index the starting address of the read relative to 12285. The first three
possible starts straddle the page boundary. -/
def location (pc addr k : Nat) : Nat :=
  if pc = 7 then (addr - 8192) / 8 else 512 + (addr - k - 12285)

def reason : Denial → Nat
  | .unmapped => 0
  | .protectedPage => 1

def code : Event → Nat
  | .dependency => 0
  | .version => 1
  | .symbol => 2
  | .ran (.fault pc addr k r) => 3 + 2 * location pc addr k + reason r
  | .ran (.returned x _ _) => 9219 + x

theorem location_lt (a : Attained h (.ran (.fault pc addr k r))) :
    location pc addr k < 4608 := by
  have cases := fault_cases a
  unfold location
  split <;> omega

theorem location_injective {pc' addr' k' : Nat} {r' : Denial}
    (a : Attained h (.ran (.fault pc addr k r)))
    (b : Attained h (.ran (.fault pc' addr' k' r')))
    (equal : location pc addr k = location pc' addr' k') :
    pc = pc' ∧ addr = addr' ∧ k = k' := by
  rcases fault_cases a with ⟨rfl,_,_⟩ | ⟨rfl,_,_⟩ <;>
    rcases fault_cases b with ⟨rfl,_,_⟩ | ⟨rfl,_,_⟩ <;>
    simp [location] at equal <;> omega

private theorem reason_lt (r : Denial) : reason r < 2 := by
  cases r <;> decide

theorem fault_lt (a : Attained h (.ran (.fault pc addr k r))) :
    code (.ran (.fault pc addr k r)) < 9219 := by
  rw [code]
  have := location_lt a
  have := reason_lt r
  omega

theorem code_lt (a : Attained h e) : code e < 2^32 + 9219 := by
  match e with
  | .dependency | .version | .symbol => decide
  | .ran (.fault ..) => exact Nat.lt_trans (fault_lt a) (by decide)
  | .ran (.returned ..) =>
    have := word_lt a
    rw [code]
    omega

private theorem fault_injective {pc' addr' k' : Nat} {r' : Denial}
    (a : Attained h (.ran (.fault pc addr k r)))
    (b : Attained h (.ran (.fault pc' addr' k' r')))
    (eq : code (.ran (.fault pc addr k r)) = code (.ran (.fault pc' addr' k' r'))) :
    Event.ran (.fault pc addr k r) = .ran (.fault pc' addr' k' r') := by
  simp only [code] at eq
  have := reason_lt r
  have := reason_lt r'
  obtain ⟨rfl,rfl,rfl⟩ := location_injective a b (by omega)
  have same : reason r = reason r' := by omega
  cases r <;> cases r' <;> simp_all only [reason,Nat.zero_ne_one,Nat.one_ne_zero]

private theorem ran_injective {o o' : PageCPU.Outcome}
    (a : Attained h (.ran o)) (b : Attained h (.ran o')) (eq : code (.ran o) = code (.ran o')) :
    Event.ran o = .ran o' := by
  cases o <;> cases o'
  · exact fault_injective a b eq
  · have := fault_lt a
    rw [eq,code] at this
    omega
  · have := fault_lt b
    rw [← eq,code] at this
    omega
  · simp only [code,Nat.add_left_cancel_iff] at eq
    rw [(returns a).2,(returns b).2,fixed_second a b,eq]

theorem code_injective (a : Attained h e) (b : Attained h e') (eq : code e = code e') :
    e = e' := by
  cases e <;> cases e' <;> try rfl
  case ran.ran => exact ran_injective a b eq
  all_goals try (rename_i o; cases o)
  all_goals simp only [code] at eq; omega

theorem event_bound (seen : ∀ e ∈ es, Attained h e) (distinct : es.Nodup) :
    es.length ≤ 2^32 + 9219 := by
  have codes : (es.map code).Nodup := List.pairwise_map.mpr (List.Pairwise.imp_of_mem
    (fun ma mb ne eq => ne (code_injective (seen _ ma) (seen _ mb) eq)) distinct)
  have size : (es.map code).length ≤ (List.range (2^32 + 9219)).length := by
    apply FiniteViews.cardinality codes
    intro v mem
    obtain ⟨e,h,rfl⟩ := List.mem_map.mp mem
    exact List.mem_range.mpr (code_lt (seen e h))
  simpa using size

end AbiLean.PageBound
