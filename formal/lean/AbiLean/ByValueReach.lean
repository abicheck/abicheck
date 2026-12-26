import AbiLean.TypeSpelling
import AbiLean.RecursiveLayout

/-
  Which functions and types a changed record touches.

  A record is declared with the types of its fields (a base class counts as a
  leading field). `layout` computes size and alignment as a compiler does,
  from the declarations in scope. `Reaches` follows typedefs, `const`, array
  elements and fields, and stops at a pointer.

  `reach_is_exact` says that this is the right notion: a layout can depend on
  the record exactly when it reaches the record by value. One given edit may
  still be absorbed, for instance by padding; `edit_can_cancel` shows it.

  Not modelled: unions, bit-fields, packing, empty bases, reuse of a base's
  tail padding, virtual bases, and a pointee whose definition the client has.
  A client that reads through a pointer to a complete record is
  `FieldOffset.fires_sound`; one that has no definition to read with is
  `FieldOffset.opaque_never_broken`.
-/
namespace AbiLean.ByValueReach

open AbiLean.TypeSpelling
open AbiLean.RecursiveLayout (Summary member recordSummary endFrom end_ge Path)
open AbiLean.Layout (le_alignUp alignUp)

/-- Sizes of the scalar types and of a pointer on one target. -/
structure Target where
  scalar : String → Option Summary
  pointer : Summary

/-- Size and alignment from what is known about each record. `none` stands
for a type without a size: incomplete, a function, or without a bound. -/
def layoutReading (T : Target) (known : Name → Option Summary) :
    Reading (Option Summary) where
  scalar := T.scalar
  record := known
  undeclared _ := none
  const a := a
  ptr _ := some T.pointer
  array n a := match n, a with
    | some (n + 1), some s =>
      some ⟨(n + 1) * s.size, s.alignment, Nat.mul_pos (Nat.succ_pos n) s.size_pos,
        s.alignment_pos⟩
    | _, _ => none
  fn _ _ := none
  const_const _ := rfl
  const_array _ _ := rfl

/-- Records in scope, newest first; a body sees only the older ones. -/
abbrev Records := List (Name × List Ty)

def recordOf (fields : List (Option Summary)) : Option Summary :=
  match fields.mapM id with
  | some (s :: rest) => some (recordSummary (s :: rest) (List.cons_ne_nil _ _))
  | _ => none

def known (T : Target) (Γ : Aliases) : Records → Name → Option Summary
  | [], _ => none
  | (x, fields) :: older, n =>
    if n = x then recordOf (fields.map ((layoutReading T (known T Γ older)).of Γ))
    else known T Γ older n

/-- Size and alignment of a type, given the declarations in scope. -/
def layout (T : Target) (Γ : Aliases) (Δ : Records) : Ty → Option Summary :=
  (layoutReading T (known T Γ Δ)).of Γ

/-- Does an object of the type contain an object of a marked record? -/
def reachReading (marked : Name → Prop) : Reading Prop where
  scalar _ := False
  record := marked
  undeclared _ := False
  const a := a
  ptr _ := False
  array _ a := a
  fn _ _ := False
  const_const _ := rfl
  const_array _ _ := rfl

def reachesRecord (Γ : Aliases) (s : Name) : Records → Name → Prop
  | [], n => n = s
  | (x, fields) :: older, n =>
    if n = x then n = s ∨ ∃ t ∈ fields, (reachReading (reachesRecord Γ s older)).of Γ t
    else reachesRecord Γ s older n

def Reaches (Γ : Aliases) (Δ : Records) (s : Name) : Ty → Prop :=
  (reachReading (reachesRecord Γ s Δ)).of Γ

/-- Give the record `s` another body and leave every other declaration. -/
def edit (s : Name) (body : List Ty) : Records → Records
  | [] => []
  | (x, fields) :: older => (x, if x = s then body else fields) :: edit s body older

/-! ## No reach, no change -/

variable {T : Target} {Γ : Aliases}

/-- What holds between two readings at every typedef name holds at every type. -/
theorem of_relation {α β : Type} (R : Reading α) (S : Reading β) (rel : α → β → Prop)
    (scalar : ∀ n, rel (R.scalar n) (S.scalar n))
    (record : ∀ n, rel (R.record n) (S.record n))
    (undeclared : ∀ n, rel (R.undeclared n) (S.undeclared n))
    (const : ∀ a b, rel a b → rel (R.const a) (S.const b))
    (ptr : ∀ a b, rel a b → rel (R.ptr a) (S.ptr b))
    (array : ∀ n a b, rel a b → rel (R.array n a) (S.array n b))
    (fn : ∀ a b c d, rel a b → rel c d → rel (R.fn a c) (S.fn b d))
    (Γ : Aliases) (t : Ty) : rel (R.of Γ t) (S.of Γ t) := by
  have step : ∀ (f : Name → α) (g : Name → β), (∀ n, rel (f n) (g n)) →
      ∀ t, rel (R.at f t) (S.at g t) := by
    intro f g h t
    induction t with
    | scalar n => exact scalar n
    | record n => exact record n
    | alias n => exact h n
    | const _ ih => exact const _ _ ih
    | ptr _ ih => exact ptr _ _ ih
    | array n _ ih => exact array n _ _ ih
    | fn _ _ ihp ihr => exact fn _ _ _ _ ihp ihr
  refine step _ _ ?_ t
  induction Γ with
  | nil => exact undeclared
  | cons d older ih =>
    obtain ⟨x, body⟩ := d
    intro n
    simp only [Reading.names]
    split
    · exact step _ _ ih body
    · exact ih n

/-- Three readings of one type at once: its reach and its two layouts. -/
def together {α β : Type} (R : Reading α) (S : Reading β) : Reading (α × β) where
  scalar n := (R.scalar n, S.scalar n)
  record n := (R.record n, S.record n)
  undeclared n := (R.undeclared n, S.undeclared n)
  const a := (R.const a.1, S.const a.2)
  ptr a := (R.ptr a.1, S.ptr a.2)
  array n a := (R.array n a.1, S.array n a.2)
  fn a b := (R.fn a.1 b.1, S.fn a.2 b.2)
  const_const a := by simp [R.const_const, S.const_const]
  const_array n a := by simp [R.const_array, S.const_array]

theorem of_together {α β : Type} (R : Reading α) (S : Reading β) (Γ : Aliases) (t : Ty) :
    (together R S).of Γ t = (R.of Γ t, S.of Γ t) := by
  have fst : ((together R S).of Γ t).1 = R.of Γ t := by
    refine of_relation (together R S) R (fun a b => a.1 = b) ?_ ?_ ?_ ?_ ?_ ?_ ?_ Γ t <;>
      simp_all [together]
  have snd : ((together R S).of Γ t).2 = S.of Γ t := by
    refine of_relation (together R S) S (fun a b => a.2 = b) ?_ ?_ ?_ ?_ ?_ ?_ ?_ Γ t <;>
      simp_all [together]
  exact Prod.ext fst snd

theorem same_if_unreached (marked : Name → Prop) (k k' : Name → Option Summary)
    (agree : ∀ n, ¬ marked n → k n = k' n) (t : Ty)
    (h : ¬ (reachReading marked).of Γ t) :
    (layoutReading T k).of Γ t = (layoutReading T k').of Γ t := by
  have all := of_relation (reachReading marked)
    (together (layoutReading T k) (layoutReading T k'))
    (fun reach both => ¬ reach → both.1 = both.2)
    (fun _ _ => rfl) agree (fun _ _ => rfl) (fun _ _ h => h) (fun _ _ _ _ => rfl)
    (fun n _ _ h hn => by simp only [together, layoutReading]; rw [h hn])
    (fun _ _ _ _ _ _ _ => rfl) Γ t
  rw [of_together] at all
  exact all h

theorem unreached_record (s : Name) (body : List Ty) (Δ : Records) (n : Name)
    (h : ¬ reachesRecord Γ s Δ n) :
    known T Γ Δ n = known T Γ (edit s body Δ) n := by
  induction Δ generalizing n with
  | nil => rfl
  | cons d older ih =>
    obtain ⟨x, fields⟩ := d
    simp only [reachesRecord] at h
    by_cases hx : n = x
    · subst hx
      simp only [if_pos, not_or, not_exists, not_and] at h
      simp only [known, edit, if_neg h.1, if_pos]
      congr 1
      apply List.map_congr_left
      exact fun t ht => same_if_unreached _ _ _ ih t (h.2 t ht)
    · rw [if_neg hx] at h
      simpa only [known, edit, if_neg hx] using ih n h

/-- **A type that does not contain the record keeps its layout**, whatever
the record becomes. A pointer to the record does not contain it. -/
theorem unreached_layout (Δ : Records) (s : Name) (body : List Ty) (t : Ty)
    (h : ¬ Reaches Γ Δ s t) : layout T Γ (edit s body Δ) t = layout T Γ Δ t :=
  (same_if_unreached _ _ _ (unreached_record s body Δ) t h).symm

theorem behind_pointer (Δ : Records) (s : Name) (body : List Ty) (t : Ty) :
    layout T Γ (edit s body Δ) (.ptr t) = layout T Γ Δ (.ptr t) :=
  unreached_layout Δ s body _ (fun h => h)

/-! ## Reach, and some edit shows -/

theorem record_total {fields : List (Option Summary)} {whole : Summary}
    (h : recordOf fields = some whole) : ∀ f ∈ fields, ∃ part, f = some part := by
  have all : ∀ (fields : List (Option Summary)) (l : List Summary),
      fields.mapM id = some l → ∀ f ∈ fields, ∃ part, f = some part := by
    intro fields
    induction fields with
    | nil => intro _ _ f hf; simp at hf
    | cons a rest ih =>
      intro l hl f hf
      cases a with
      | none => simp at hl
      | some a =>
        simp only [List.mapM_cons, id, Option.bind_eq_bind, Option.some_bind,
          Option.bind_eq_some, Option.pure_def] at hl
        obtain ⟨l', hl', _⟩ := hl
        rcases List.mem_cons.mp hf with rfl | hf
        · exact ⟨a, rfl⟩
        · exact ih l' hl' f hf
  unfold recordOf at h
  split at h
  · rename_i hl
    exact all _ _ hl
  · cases h

theorem record_contains {fields : List (Option Summary)} {whole part : Summary}
    (h : recordOf fields = some whole) (mem : some part ∈ fields) :
    part.size ≤ whole.size := by
  have collect : ∀ (fields : List (Option Summary)) (l : List Summary),
      fields.mapM id = some l → some part ∈ fields → part ∈ l := by
    intro fields
    induction fields with
    | nil => intro l _ m; simp at m
    | cons a rest ih =>
      intro l hl m
      cases a with
      | none => simp at hl
      | some a =>
        simp only [List.mapM_cons, id, Option.bind_eq_bind, Option.some_bind,
          Option.bind_eq_some, Option.pure_def, Option.some.injEq] at hl
        obtain ⟨l', hl', rfl⟩ := hl
        simp only [List.mem_cons, Option.some.injEq] at m ⊢
        exact m.imp id (ih l' hl')
  have fits : ∀ (l : List Summary) (e : Nat), part ∈ l → part.size ≤ endFrom e l := by
    intro l
    induction l with
    | nil => intro _ m; simp at m
    | cons a rest ih =>
      intro e m
      rcases List.mem_cons.mp m with rfl | m
      · exact Nat.le_trans (Nat.le_add_left _ _) (end_ge _ rest)
      · exact ih _ m
  unfold recordOf at h
  split at h
  · rename_i s rest hl
    injection h with h
    subst h
    exact Nat.le_trans (fits _ 0 (collect _ _ hl mem))
      (le_alignUp _ _ (recordSummary (s :: rest) (List.cons_ne_nil _ _)).alignment_pos)
  · cases h

/-- Whatever contains a record is at least as large. -/
theorem contains_type {marked : Name → Prop} {k : Name → Option Summary} {low : Nat}
    (records : ∀ n, marked n → ∀ S, k n = some S → low ≤ S.size) (t : Ty)
    (h : (reachReading marked).of Γ t) {S : Summary}
    (hS : (layoutReading T k).of Γ t = some S) : low ≤ S.size := by
  refine of_relation (reachReading marked) (layoutReading T k)
    (fun reach l => reach → ∀ S, l = some S → low ≤ S.size)
    (fun _ f => f.elim) records (fun _ f => f.elim) (fun _ _ h => h)
    (fun _ _ _ f => f.elim) ?_ (fun _ _ _ _ _ _ f => f.elim) Γ t h S hS
  intro n a b ih reach S hS
  simp only [layoutReading] at hS
  split at hS
  · injection hS with hS
    subst hS
    exact Nat.le_trans (ih reach _ rfl) (Nat.le_mul_of_pos_left _ (Nat.succ_pos _))
  · cases hS

/-- A record that is not declared yet is contained in nothing complete. -/
theorem undeclared_in_nothing {s : Name} {Δ : Records} (fresh : s ∉ Δ.map Prod.fst)
    (n : Name) (h : reachesRecord Γ s Δ n) : known T Γ Δ n = none := by
  induction Δ generalizing n with
  | nil => rfl
  | cons d older ih =>
    obtain ⟨x, fields⟩ := d
    simp only [List.map_cons, List.mem_cons, not_or] at fresh
    by_cases hx : n = x
    · subst hx
      simp only [reachesRecord, known, if_pos] at h ⊢
      rcases h with same | ⟨t, ht, reach⟩
      · exact absurd same.symm fresh.1
      · cases hS : recordOf (fields.map ((layoutReading T (known T Γ older)).of Γ)) with
        | none => rfl
        | some S =>
          obtain ⟨P, hP⟩ := record_total hS _ (List.mem_map_of_mem _ ht)
          exact absurd (contains_type (low := P.size + 1)
            (fun n r S hS => by rw [ih fresh.2 n r] at hS; cases hS) t reach hP)
            (Nat.not_succ_le_self _)
    · simp only [reachesRecord, known, if_neg hx] at h ⊢
      exact ih fresh.2 n h

theorem contains_record {s : Name} {Δ : Records} (unique : (Δ.map Prod.fst).Nodup)
    {Z : Summary} (hZ : known T Γ Δ s = some Z) (n : Name)
    (h : reachesRecord Γ s Δ n) {S : Summary} (hS : known T Γ Δ n = some S) :
    Z.size ≤ S.size := by
  induction Δ generalizing n S with
  | nil => simp [known] at hS
  | cons d older ih =>
    obtain ⟨x, fields⟩ := d
    simp only [List.map_cons, List.nodup_cons] at unique
    by_cases hn : n = x
    · by_cases hs : s = x
      · subst hs
        subst hn
        rw [hZ] at hS
        injection hS with hS
        exact Nat.le_of_eq (congrArg _ hS)
      · subst hn
        simp only [reachesRecord, known, if_pos, if_neg hs] at h hS hZ
        rcases h with same | ⟨t, ht, reach⟩
        · exact absurd same.symm hs
        · obtain ⟨P, hP⟩ := record_total hS _ (List.mem_map_of_mem _ ht)
          exact Nat.le_trans
            (contains_type (fun n r S hS => ih unique.2 hZ n r hS) t reach hP)
            (record_contains hS (hP ▸ List.mem_map_of_mem _ ht))
    · simp only [reachesRecord, known, if_neg hn] at h hS
      by_cases hs : s = x
      · rw [undeclared_in_nothing (hs ▸ unique.1) n h] at hS
        cases hS
      · simp only [known, if_neg hs] at hZ
        exact ih unique.2 hZ n h hS

theorem edit_names (s : Name) (body : List Ty) (Δ : Records) :
    (edit s body Δ).map Prod.fst = Δ.map Prod.fst := by
  induction Δ with
  | nil => rfl
  | cons d older ih => simp [edit, ih]

theorem reach_mono {marked marked' : Name → Prop} (h : ∀ n, marked n → marked' n) (t : Ty) :
    (reachReading marked).of Γ t → (reachReading marked').of Γ t :=
  of_relation (reachReading marked) (reachReading marked') (fun a b => a → b)
    (fun _ h => h) h (fun _ h => h) (fun _ _ h => h) (fun _ _ _ h => h)
    (fun _ _ _ h => h) (fun _ _ _ _ _ _ h => h) Γ t

/-- An edit of the record does not hide who contains it. -/
theorem reach_survives (s : Name) (body : List Ty) (Δ : Records) (n : Name)
    (h : reachesRecord Γ s Δ n) : reachesRecord Γ s (edit s body Δ) n := by
  induction Δ generalizing n with
  | nil => exact h
  | cons d older ih =>
    obtain ⟨x, fields⟩ := d
    by_cases hn : n = x
    · simp only [edit, reachesRecord, if_pos hn] at h ⊢
      by_cases hx : x = s
      · exact .inl (hn.trans hx)
      · rw [if_neg hx]
        exact h.imp_right fun ⟨t, ht, r⟩ => ⟨t, ht, reach_mono ih t r⟩
    · simp only [edit, reachesRecord, if_neg hn] at h ⊢
      exact ih n h

/-- `char bytes[n + 1]`, as the only field. -/
def bytes (n : Nat) : List Ty := [.array (some (n + 1)) (.scalar "char")]

theorem known_bytes (char : T.scalar "char" = some ⟨1, 1, by decide, by decide⟩)
    {s : Name} {Δ : Records} (declared : s ∈ Δ.map Prod.fst) (n : Nat) :
    ∃ Z, known T Γ (edit s (bytes n) Δ) s = some Z ∧ n < Z.size := by
  induction Δ with
  | nil => simp at declared
  | cons d older ih =>
    obtain ⟨x, fields⟩ := d
    by_cases hx : x = s
    · subst hx
      simp only [edit, if_pos, known, bytes, List.map_cons, List.map_nil, Reading.of,
        Reading.at, layoutReading, char]
      let part : Summary := ⟨(n + 1) * 1, 1, by omega, by decide⟩
      refine ⟨_, rfl, Nat.lt_of_lt_of_le (m := part.size) (by simp [part])
        (record_contains (fields := [some part]) rfl (List.mem_cons_self _ _))⟩
    · have := ih (by simpa [Ne.symm hx] using declared)
      simpa only [edit, known, if_neg (Ne.symm hx)] using this

/-- **By-value reach is exact.** Some edit of a declared record changes the
layout of a complete type exactly when the type contains the record. -/
theorem reach_is_exact (char : T.scalar "char" = some ⟨1, 1, by decide, by decide⟩)
    {s : Name} {Δ : Records} (unique : (Δ.map Prod.fst).Nodup)
    (declared : s ∈ Δ.map Prod.fst) (t : Ty) (complete : layout T Γ Δ t ≠ none) :
    Reaches Γ Δ s t ↔ ∃ body, layout T Γ (edit s body Δ) t ≠ layout T Γ Δ t := by
  constructor
  · intro reach
    cases hS : layout T Γ Δ t with
    | none => exact absurd hS complete
    | some S =>
      refine ⟨bytes S.size, fun same => ?_⟩
      obtain ⟨Z, hZ, large⟩ := known_bytes (Γ := Γ) char declared S.size
      have kept := reach_mono (reach_survives s (bytes S.size) Δ) t reach
      have small := contains_type
        (fun n r S hS => contains_record ((edit_names s _ Δ).symm ▸ unique) hZ n r hS)
        t kept same
      omega
  · rintro ⟨body, change⟩
    exact Classical.byContradiction fun h => change (unreached_layout Δ s body t h)

/-! ## A definition that becomes public -/

/-- **Completing an incomplete record moves nothing.** Every type that had a
layout before the definition was published keeps it. -/
theorem publishing_a_definition (Δ : Records) (s : Name) (body : List Ty)
    (incomplete : known T Γ Δ s = none) (t : Ty) {S : Summary}
    (h : layout T Γ Δ t = some S) : layout T Γ ((s, body) :: Δ) t = some S := by
  refine of_relation (layoutReading T (known T Γ Δ))
    (layoutReading T (known T Γ ((s, body) :: Δ)))
    (fun a b => ∀ S, a = some S → b = some S)
    (fun _ _ h => h) ?_ (fun _ _ h => h) (fun _ _ h => h) (fun _ _ _ _ h => h) ?_
    (fun _ _ _ _ _ _ _ h => h) Γ t S h
  · intro n S hn
    have : n ≠ s := by rintro rfl; rw [show known T Γ Δ n = some S from hn] at incomplete; cases incomplete
    simpa [layoutReading, known, this] using hn
  · intro n a b ih S hS
    cases a with
    | none => cases n with
      | none => simp [layoutReading] at hS
      | some n => cases n <;> simp [layoutReading] at hS
    | some a => rw [ih a rfl]; exact hS

/-! ## Access through a container -/

/-- Follow one access path and then another: `outer.rows[i]` and `.value`. -/
def comp {a b c : RecursiveLayout.Ty} : Path a b → Path b c → Path a c
  | .here _, q => q
  | .index n i hi p, q => .index n i hi (comp p q)
  | .field before requested after p, q => .field before requested after (comp p q)

theorem comp_offset {a b c : RecursiveLayout.Ty} (p : Path a b) (q : Path b c) :
    (comp p q).offset = p.offset + q.offset := by
  induction p with
  | here => simp [comp, Path.offset]
  | index _ _ _ _ ih | field _ _ _ _ ih => simp [comp, Path.offset, ih, Nat.add_assoc]

/-- **A move inside shows through the container** when the contained object
itself stays in place. -/
theorem inner_move_shows {a b c a' b' c' : RecursiveLayout.Ty} (p : Path a b) (q : Path b c)
    (p' : Path a' b') (q' : Path b' c') (placed : p.offset = p'.offset) :
    (comp p q).offset = (comp p' q').offset ↔ q.offset = q'.offset := by
  rw [comp_offset, comp_offset, placed]
  exact ⟨Nat.add_left_cancel, congrArg _⟩

namespace Example
open RecursiveLayout (Ty record)
open RecursiveLayout.Example (byteTy wordTy)

def longTy := RecursiveLayout.Ty.scalar ⟨8, 8, by decide, by decide⟩

/-- `{int skip; int value;}` becomes `{int value; long wide;}`. -/
def before : RecursiveLayout.Ty := .record (0, wordTy) [(0, wordTy)]
def after : RecursiveLayout.Ty := .record (0, wordTy) [(0, longTy)]

/-- **One edit can cancel out for one field.** In `{char tag; inner x;}` the
field `x.value` stays at byte 8: it moved to the front of `inner`, and the
new alignment of `inner` moved `x` from byte 4 to byte 8. So a contained
change must be judged on the container, not assumed to show at every field. -/
theorem edit_can_cancel :
    let value : Path before wordTy := .field [(0, wordTy)] 0 [] (.here _)
    let value' : Path after wordTy := .field [] 0 [(0, longTy)] (.here _)
    let x : Path (.record (0, byteTy) [(0, before)]) before := .field [(0, byteTy)] 0 [] (.here _)
    let x' : Path (.record (0, byteTy) [(0, after)]) after := .field [(0, byteTy)] 0 [] (.here _)
    value.offset ≠ value'.offset ∧ (comp x value).offset = (comp x' value').offset := by
  decide

end Example
end AbiLean.ByValueReach
