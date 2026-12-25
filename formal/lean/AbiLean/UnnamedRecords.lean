import AbiLean.ReservedSpace

/-
  Consecutive fields `mid` of a struct wrapped in an unnamed struct (C11), or
  taken out of one. Source reaches the fields by the same names; the question
  is whether they stay where they were.

  A change inside a wrapper that stays in place moves the promoted field by
  the same distance: that is `ByValueReach.inner_move_shows`, which holds for
  a member with or without a name.
  Not modelled: unnamed unions, bit-fields and packing.
-/
namespace AbiLean.UnnamedRecords

open AbiLean.Layout hiding sizeOf
open AbiLean.ReservedSpace (alignUp_eq_iff dvd_alignUp)

/-- The unnamed struct as one field of the outer struct. -/
def wrapper (mid : List FType) : FType := ⟨"struct {}", Layout.sizeOf mid, maxAlign mid⟩

/-- Offsets of the promoted fields, counted from the outer struct. -/
def promoted (pre mid : List FType) : List Nat :=
  (offsets mid).map (alignUp (endFrom 0 pre) (wrapper mid).align + ·)

theorem alignUp_shift {a o : Nat} (ha : 0 < a) (h : a ∣ o) (x : Nat) :
    alignUp (o + x) a = o + alignUp x a := by
  have low := le_alignUp x a ha
  have high := alignUp_lt x a ha
  exact (alignUp_eq_iff ha (Nat.dvd_add h (dvd_alignUp x a))).mpr (by omega)

/-- A field list placed at a common multiple of its alignments is a shifted
copy of the list placed at zero. -/
theorem offsetsFrom_shift {o : Nat} (ts : List FType)
    (h : ∀ t ∈ ts, 0 < t.align ∧ t.align ∣ o) (x : Nat) :
    offsetsFrom (o + x) ts = (offsetsFrom x ts).map (o + ·) := by
  induction ts generalizing x with
  | nil => rfl
  | cons t ts ih =>
    obtain ⟨pos, dvd⟩ := h t (List.mem_cons_self _ _)
    simp only [offsetsFrom, List.map_cons, alignUp_shift pos dvd, Nat.add_assoc,
      ih fun u hu => h u (List.mem_cons_of_mem _ hu)]

theorem align_le_max {ts : List FType} {t : FType} (h : t ∈ ts) (m : Nat) :
    t.align ≤ ts.foldl (fun m t => max m t.align) m := by
  induction ts generalizing m with
  | nil => simp at h
  | cons u us ih =>
    rcases List.mem_cons.mp h with rfl | h
    · exact Nat.le_trans (Nat.le_max_right _ _) (foldl_max_ge us _)
    · exact ih h _

/-- C alignments are powers of two, so each divides the largest. -/
theorem align_dvd_max {ts : List FType} (powers : ∀ t ∈ ts, ∃ k, t.align = 2 ^ k)
    {t : FType} (h : t ∈ ts) : t.align ∣ maxAlign ts := by
  have power : ∀ (us : List FType) (m : Nat), (∃ k, m = 2 ^ k) →
      (∀ t ∈ us, ∃ k, t.align = 2 ^ k) →
      ∃ k, us.foldl (fun m t => max m t.align) m = 2 ^ k := by
    intro us
    induction us with
    | nil => exact fun _ h _ => h
    | cons u us ih =>
      intro m hm hu
      refine ih _ ?_ fun t ht => hu t (List.mem_cons_of_mem _ ht)
      show ∃ k, max m u.align = 2 ^ k
      rcases Nat.le_total m u.align with le | le
      · rw [Nat.max_eq_right le]; exact hu u (List.mem_cons_self _ _)
      · rw [Nat.max_eq_left le]; exact hm
  obtain ⟨j, hj⟩ := power ts 1 ⟨0, rfl⟩ powers
  obtain ⟨i, hi⟩ := powers t h
  have le := align_le_max h 1
  unfold maxAlign
  rw [hi, hj] at le ⊢
  exact Nat.pow_dvd_pow 2 ((Nat.pow_le_pow_iff_right (by decide)).mp le)

/-- **Wrapping in place.** The promoted fields keep their offsets if and only
if the first of them already stood at a multiple of the wrapper's alignment. -/
theorem wrapped_in_place_iff (pre : List FType) (first : FType) (rest : List FType)
    (powers : ∀ t ∈ first :: rest, ∃ k, t.align = 2 ^ k) :
    promoted pre (first :: rest) = offsetsFrom (endFrom 0 pre) (first :: rest) ↔
      maxAlign (first :: rest) ∣ alignUp (endFrom 0 pre) first.align := by
  have pos : ∀ t ∈ first :: rest, 0 < t.align := by
    intro t ht
    obtain ⟨k, hk⟩ := powers t ht
    rw [hk]; exact Nat.pos_pow_of_pos k (by decide)
  have fpos := pos first (List.mem_cons_self _ _)
  have mpos : 0 < maxAlign (first :: rest) := foldl_max_ge _ _
  have zero : alignUp 0 first.align = 0 :=
    (alignUp_eq_iff fpos (Nat.dvd_zero _)).mpr (by omega)
  constructor
  · intro h
    have h0 := (List.cons.inj h).1
    simp only [wrapper, zero, Nat.add_zero] at h0
    exact h0 ▸ dvd_alignUp _ _
  · intro h
    have base : alignUp (endFrom 0 pre) (maxAlign (first :: rest)) =
        alignUp (endFrom 0 pre) first.align := by
      refine (alignUp_eq_iff mpos h).mpr ⟨le_alignUp _ _ fpos, ?_⟩
      have := alignUp_lt (endFrom 0 pre) first.align fpos
      have := align_le_max (List.mem_cons_self first rest) 1
      unfold maxAlign
      omega
    simp only [promoted, wrapper, base, offsets, offsetsFrom, zero, List.map_cons, Nat.add_zero,
      Nat.zero_add, List.cons.injEq, true_and]
    rw [offsetsFrom_shift]
    intro t ht
    have mem := List.mem_cons_of_mem first ht
    exact ⟨pos t mem, Nat.dvd_trans (align_dvd_max powers mem) h⟩

theorem endFrom_shift {o : Nat} (ts : List FType)
    (h : ∀ t ∈ ts, 0 < t.align ∧ t.align ∣ o) (x : Nat) :
    endFrom (o + x) ts = o + endFrom x ts := by
  induction ts generalizing x with
  | nil => rfl
  | cons t ts ih =>
    obtain ⟨pos, dvd⟩ := h t (List.mem_cons_self _ _)
    simp only [endFrom, alignUp_shift pos dvd, Nat.add_assoc,
      ih fun u hu => h u (List.mem_cons_of_mem _ hu)]

/-- The field after a wrapper placed at a multiple of its alignment keeps its
offset when the wrapper has no tail padding. -/
theorem next_kept (pre mid : List FType) (next : FType)
    (powers : ∀ t ∈ mid, ∃ k, t.align = 2 ^ k)
    (placed : maxAlign mid ∣ endFrom 0 pre) (full : Layout.sizeOf mid = endFrom 0 mid) :
    alignUp (endFrom 0 (pre ++ [wrapper mid])) next.align =
      alignUp (endFrom 0 (pre ++ mid)) next.align := by
  have mpos : 0 < maxAlign mid := foldl_max_ge _ _
  have base : alignUp (endFrom 0 pre) (maxAlign mid) = endFrom 0 pre :=
    (alignUp_eq_iff mpos placed).mpr (by omega)
  have ends : endFrom (endFrom 0 pre) mid = endFrom 0 pre + endFrom 0 mid := by
    refine endFrom_shift mid (fun t ht => ⟨?_, Nat.dvd_trans (align_dvd_max powers ht) placed⟩) 0
    obtain ⟨k, hk⟩ := powers t ht
    rw [hk]; exact Nat.pos_pow_of_pos k (by decide)
  rw [ReservedSpace.endFrom_split, ReservedSpace.endFrom_split, ends]
  simp [endFrom, wrapper, full, base]

/-- `{char a; char b; int c;}`: wrapping `b` and `c` moves `b` from 1 to 4. -/
theorem unaligned_wrapper_moves :
    offsetsFrom (endFrom 0 [tChar]) [tChar, tInt] = [1, 4] ∧
      promoted [tChar] [tChar, tInt] = [4, 8] := by decide

/-- `{int a; char b; char c;}`: wrapping `a` and `b` keeps both, but their
struct now ends with padding and `c` moves from 5 to 8. -/
theorem tail_padding_moves_next :
    promoted [] [tInt, tChar] = offsets [tInt, tChar] ∧
      offsets [tInt, tChar, tChar] = [0, 4, 5] ∧
      offsets [wrapper [tInt, tChar], tChar] = [0, 8] := by decide

end AbiLean.UnnamedRecords
