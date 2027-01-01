/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataPlan
import AbiLean.PageRead

/-!
# Which overlapping writes can change a read?

The policy is fixed. A successful read observes each byte of its window.
A failed read observes only the first denied offset and reason. A change
of order can be witnessed by swapping the last two writes.
-/
namespace AbiLean.PageOrder
open DataMemory (Memory write encode encode_length)
open DataPlan (Patch Covers applyAll)
open PageRead (Policy Allowed First Denial read)

def byte (a : Patch) (addr : Nat) : Option UInt8 := (encode a.value 8)[addr-a.addr]?

def Agree (p n : Nat) (ps : List Patch) : Prop :=
  ∀ i < n, ∀ a ∈ ps, ∀ b ∈ ps, Covers a (p+i) → Covers b (p+i) →
    byte a (p+i) = byte b (p+i)

def Conflict (p n : Nat) (ps : List Patch) : Prop :=
  ∃ i < n, ∃ a ∈ ps, ∃ b ∈ ps, Covers a (p+i) ∧ Covers b (p+i) ∧
    byte a (p+i) ≠ byte b (p+i)

instance (p n : Nat) (ps : List Patch) : Decidable (Conflict p n ps) := by
  unfold Conflict Covers
  infer_instance

def Invariant (mem : Memory) (policy : Policy) (p n : Nat) (ps : List Patch) : Prop :=
  ∀ qs, ps.Perm qs →
    read (applyAll mem ps) policy p n = read (applyAll mem qs) policy p n

def Last (ps : List Patch) (addr : Nat) (a : Patch) : Prop :=
  ∃ front tail, ps = front ++ a :: tail ∧ Covers a addr ∧ ∀ b ∈ tail, ¬ Covers b addr

variable {mem : Memory} {policy : Policy} {p n addr k : Nat} {r : Denial}
  {a b : Patch} {ps qs : List Patch}

theorem agree_iff : Agree p n ps ↔ ¬ Conflict p n ps := by
  constructor
  · rintro agree ⟨i,lt,a,ha,b,hb,ca,cb,ne⟩
    exact ne (agree i lt a ha b hb ca cb)
  · intro no i lt a ha b hb ca cb
    exact Decidable.not_not.mp (fun ne => no ⟨i,lt,a,ha,b,hb,ca,cb,ne⟩)

theorem last_or_away (ps : List Patch) (addr : Nat) :
    (∃ a, Last ps addr a) ∨ (∀ a ∈ ps, ¬ Covers a addr) := by
  induction ps with
  | nil => exact .inr (by simp)
  | cons a ps ih =>
    rcases ih with ⟨b,front,tail,eq,c,away⟩ | away
    · exact .inl ⟨b,a::front,tail,by rw [eq,List.cons_append],c,away⟩
    · letI : Decidable (Covers a addr) := by unfold Covers; infer_instance
      by_cases c : Covers a addr
      · exact .inl ⟨a,[],ps,rfl,c,away⟩
      · right
        intro b mem
        rcases List.mem_cons.mp mem with rfl | h
        · exact c
        · exact away _ h

theorem Last.member (last : Last ps addr a) : a ∈ ps ∧ Covers a addr := by
  obtain ⟨front,tail,rfl,hit,_⟩ := last
  exact ⟨List.mem_append.mpr (.inr (List.mem_cons_self _ _)),hit⟩

private theorem append (mem : Memory) (ps qs : List Patch) :
    applyAll mem (ps ++ qs) = applyAll (applyAll mem ps) qs := by
  induction ps generalizing mem with
  | nil => rfl
  | cons p ps ih => exact ih (write mem p.addr p.value)

private theorem untouched (mem : Memory) (away : ∀ a ∈ ps, ¬ Covers a addr) :
    applyAll mem ps addr = mem addr := by
  induction ps generalizing mem with
  | nil => rfl
  | cons a ps ih =>
    rw [applyAll,ih _ (fun _ h => away _ (List.mem_cons_of_mem _ h))]
    apply DataMemory.unchanged
    rcases Nat.lt_or_ge addr a.addr with lt | ge
    · exact .inl lt
    · exact .inr (Nat.le_of_not_gt (fun lt => away a (List.mem_cons_self _ _) ⟨ge,lt⟩))

theorem Last.writes (last : Last ps addr a) (mem : Memory) :
    applyAll mem ps addr = byte a addr := by
  obtain ⟨front,tail,rfl,c,away⟩ := last
  rw [append,applyAll,untouched _ away,write,if_neg (by unfold Covers at c; omega)]
  rfl

theorem byte_present (c : Covers a addr) : byte a addr ≠ none := by
  have lt : addr - a.addr < (encode a.value 8).length := by
    rw [encode_length]
    unfold Covers at c
    omega
  rw [byte,List.getElem?_eq_getElem lt]
  exact Option.some_ne_none _

theorem backed (initial : ∀ i < n, mem (p+i) ≠ none) (ps : List Patch) :
    ∀ i < n, applyAll mem ps (p+i) ≠ none := by
  intro i lt
  rcases last_or_away ps (p+i) with ⟨a,last⟩ | away
  · rw [last.writes]
    exact byte_present last.member.2
  · rw [untouched _ away]
    exact initial i lt

theorem fault (initial : ∀ i < n, mem (p+i) ≠ none)
    (first : First policy p n k r) (ps : List Patch) :
    read (applyAll mem ps) policy p n = some (.fault k r) :=
  (PageRead.fault_iff (backed initial ps)).mpr first

private theorem expose (hit : a ∈ ps) : ∃ front, ps.Perm (front ++ [a]) := by
  obtain ⟨front,tail,rfl⟩ := List.mem_iff_append.mp hit
  exact ⟨front ++ tail,List.perm_middle.trans (List.perm_append_singleton _ _).symm⟩

/-- The byte relation for disjoint patches also gives exactly the individual
byte values reachable by reordering arbitrary patches. Different addresses
may require different permutations. -/
theorem reachable_byte_iff {v : Option UInt8} :
    (∃ qs, ps.Perm qs ∧ applyAll mem qs addr = v) ↔ DataPlan.Byte mem ps addr v := by
  constructor
  · rintro ⟨qs,perm,rfl⟩
    rcases last_or_away qs addr with ⟨a,last⟩ | away
    · exact .inl ⟨a,perm.mem_iff.mpr last.member.1,last.member.2,(last.writes mem).symm⟩
    · exact .inr ⟨fun b h => away b (perm.mem_iff.mp h),(untouched mem away).symm⟩
  · rintro (⟨a,ha,c,rfl⟩ | ⟨away,rfl⟩)
    · obtain ⟨front,perm⟩ := expose ha
      have last : Last (front ++ [a]) addr a := ⟨_,[],rfl,c,by simp⟩
      exact ⟨_,perm,last.writes mem⟩
    · exact ⟨_,List.Perm.refl _,untouched mem away⟩

theorem Agree.same (agree : Agree p n ps) (perm : ps.Perm qs) (mem : Memory) :
    ∀ i < n, applyAll mem ps (p+i) = applyAll mem qs (p+i) := by
  intro i lt
  rcases last_or_away ps (p+i) with ⟨a,h⟩ | away
  · rcases last_or_away qs (p+i) with ⟨b,g⟩ | miss
    · rw [h.writes,g.writes]
      exact agree i lt a h.member.1 b (perm.mem_iff.mpr g.member.1) h.member.2 g.member.2
    · exact False.elim (miss a (perm.mem_iff.mp h.member.1) h.member.2)
  · rw [untouched _ away,untouched _ (fun b h => away b (perm.mem_iff.mpr h))]

theorem Agree.invariant (agree : Agree p n ps) (mem : Memory) (policy : Policy) :
    Invariant mem policy p n ps :=
  fun _ perm => PageRead.transport (agree.same perm mem) (fun _ _ => rfl)

def Swap (mem : Memory) (policy : Policy) (p n : Nat) (ps : List Patch) : Prop :=
  ∃ front a b x y, ps.Perm (front ++ [a,b]) ∧ ps.Perm (front ++ [b,a]) ∧
    read (applyAll mem (front ++ [a,b])) policy p n = some (.value x) ∧
    read (applyAll mem (front ++ [b,a])) policy p n = some (.value y) ∧ x ≠ y

/-- The final two patches alone exchange places. Both read outcomes are
values and both runs have the same prefix, even if a patch occurs repeatedly. -/
theorem Conflict.swap (conflict : Conflict p n ps)
    (initial : ∀ i < n, mem (p+i) ≠ none) (allow : Allowed policy p n) :
    Swap mem policy p n ps := by
  obtain ⟨i,lt,a,ha,b,hb,ca,cb,ne⟩ := conflict
  have diff : b ≠ a := by intro eq; subst b; exact ne rfl
  obtain ⟨rest,h₁⟩ := expose hb
  have a' : a ∈ rest := by
    rcases List.mem_append.mp (h₁.mem_iff.mp ha) with hit | hit
    · exact hit
    · exact False.elim (diff (List.mem_singleton.mp hit).symm)
  obtain ⟨front,h₂⟩ := expose a'
  have move : ps.Perm (front ++ [a,b]) := by
    simpa [List.append_assoc] using h₁.trans (h₂.append_right [b])
  have swap : ps.Perm (front ++ [b,a]) :=
    move.trans (List.Perm.append_left front (List.Perm.swap b a []))
  have lastB : Last (front ++ [a,b]) (p+i) b :=
    ⟨front ++ [a],[],by simp,cb,by simp⟩
  have lastA : Last (front ++ [b,a]) (p+i) a :=
    ⟨front ++ [b],[],by simp,ca,by simp⟩
  obtain ⟨x,l⟩ := PageRead.load_exists (backed initial (front ++ [a,b]))
  obtain ⟨y,r⟩ := PageRead.load_exists (backed initial (front ++ [b,a]))
  have left := PageRead.value_iff.mpr ⟨allow,l⟩
  have right := PageRead.value_iff.mpr ⟨allow,r⟩
  refine ⟨front,a,b,x,y,move,swap,left,right,?_⟩
  intro eq
  have same := (PageRead.value_eq_iff left right).mp eq i lt
  rw [lastB.writes,lastA.writes] at same
  exact ne same.symm

theorem Swap.changes (swap : Swap mem policy p n ps) : ¬ Invariant mem policy p n ps := by
  obtain ⟨front,a,b,x,y,h,g,left,right,ne⟩ := swap
  intro same
  have eq := (same _ h).symm.trans (same _ g)
  rw [left,right] at eq
  exact ne (PageRead.Result.value.inj (Option.some.inj eq))

theorem invariant_iff (initial : ∀ i < n, mem (p+i) ≠ none) :
    Invariant mem policy p n ps ↔ (Allowed policy p n → Agree p n ps) := by
  constructor
  · intro same allow
    exact agree_iff.mpr fun conflict => (conflict.swap initial allow).changes same
  · intro pass
    obtain ⟨out,ok⟩ := PageRead.total (policy := policy) initial
    cases out with
    | fault k r =>
      have first := (PageRead.fault_iff initial).mp ok
      exact fun qs _ => (fault initial first ps).trans (fault initial first qs).symm
    | value v => exact (pass (PageRead.value_iff.mp ok).1).invariant _ _

theorem conflict_iff (initial : ∀ i < n, mem (p+i) ≠ none) :
    ¬ Invariant mem policy p n ps ↔ Allowed policy p n ∧ Conflict p n ps := by
  letI : Decidable (Allowed policy p n) := by unfold Allowed; infer_instance
  rw [invariant_iff initial,agree_iff,Decidable.not_imp_iff_and_not,Decidable.not_not]

theorem swap_iff (initial : ∀ i < n, mem (p+i) ≠ none) :
    Swap mem policy p n ps ↔ ¬ Invariant mem policy p n ps := by
  refine ⟨Swap.changes,?_⟩
  intro changed
  obtain ⟨allow,conflict⟩ := (conflict_iff initial).mp changed
  exact conflict.swap initial allow

/-- The finite test visits the window and pairs of patches. Its result
is independent of the initial byte values whenever the range is backed. -/
def stable (policy : Policy) (p n : Nat) (ps : List Patch) : Bool :=
  letI : Decidable (Allowed policy p n) := by unfold Allowed; infer_instance
  decide (Allowed policy p n → ¬ Conflict p n ps)

theorem stable_iff (initial : ∀ i < n, mem (p+i) ≠ none) :
    stable policy p n ps = true ↔ Invariant mem policy p n ps := by
  rw [invariant_iff initial,agree_iff]
  simp [stable]

end AbiLean.PageOrder
