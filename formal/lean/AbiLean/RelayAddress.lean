/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayPatch

/-!
# Relocations in a shared address space

The executable already uses absolute addresses. Each library uses relative
addresses in its own two-page window. The word map records a write at its
starting address. Agreement holds even for repeated writes and for a prefix
ending at lookup failure. A separate alignment result rules out partial
overlap of distinct eight-byte slots.
-/
namespace AbiLean.RelayAddress
open DsoLoad (Bytes)
open DsoCall (Words)
open NeededBinding (Biases Target address)
open RelayPatch (Owner Location Write Store install)

def base (bias : Biases) : Owner → Nat
  | none => 0
  | some x => bias x

def physical (bias : Biases) (loc : Location) : Nat := base bias loc.1 + loc.2

def Inside (names : List Bytes) : Location → Prop
  | (none,k) => 0x400000 ≤ k ∧ k < 0x402000
  | (some x,k) => x ∈ names ∧ k < 8192

def Fits (names : List Bytes) (ps : List Write) : Prop :=
  ∀ p ∈ ps, Inside names p.slot

def Admissible (names : List Bytes) (bias : Biases) : Prop :=
  (∀ x ∈ names, DsoCall.Bias (bias x)) ∧
  ∀ x ∈ names, ∀ y ∈ names, x ≠ y →
    bias x + 8192 ≤ bias y ∨ bias y + 8192 ≤ bias x

def emit (bias : Biases) (w : Words) : List Write → Words
  | [] => w
  | p :: ps => emit bias
      (DsoCall.relocate w (physical bias p.slot) (bias p.target.owner) p.target.sym.value) ps

variable {names : List Bytes} {bias : Biases} {loc other : Location}
  {ps : List Write} {p : Write}

theorem physical_eq (ok : Admissible names bias)
    (left : Inside names loc) (right : Inside names other) :
    physical bias loc = physical bias other ↔ loc = other := by
  refine ⟨?_,congrArg (physical bias)⟩
  rcases loc with ⟨_|x,k⟩ <;> rcases other with ⟨_|y,j⟩ <;>
    simp only [Inside,physical,base,Nat.zero_add] at left right ⊢
  · intro eq
    rw [eq]
  · have start := (ok.1 y right.1).1
    omega
  · have start := (ok.1 x left.1).1
    omega
  · by_cases eq : x = y
    · subst y
      intro same
      rw [Nat.add_left_cancel same]
    · have apart := ok.2 x left.1 y right.1 eq
      omega

theorem canonical (ok : Admissible names bias) (inside : Inside names loc) :
    physical bias loc < 2^47 := by
  rcases loc with ⟨_|x,k⟩ <;> simp only [physical,base,Inside] at inside ⊢
  · omega
  · have bound := (ok.1 x inside.1).2.2
    omega

theorem target_canonical (ok : Admissible names bias) {t : Target}
    (owner : t.owner ∈ names) (bound : t.sym.value < 8192) :
    address bias t < 2^47 :=
  canonical ok (loc := (some t.owner,t.sym.value)) ⟨owner,bound⟩

theorem aligned_word (ok : Admissible names bias) (inside : Inside names loc)
    (aligned : loc.2 % 8 = 0) :
    physical bias loc % 8 = 0 ∧ physical bias loc + 8 ≤ 2^47 := by
  have bound := canonical ok inside
  rcases loc with ⟨_|x,k⟩ <;> simp only [physical,base,Inside] at inside aligned bound ⊢
  · omega
  · have align := (ok.1 x inside.1).2.1
    omega

theorem disjoint_words (ok : Admissible names bias)
    (left : Inside names loc) (right : Inside names other)
    (a : loc.2 % 8 = 0) (b : other.2 % 8 = 0) (diff : loc ≠ other) :
    physical bias loc + 8 ≤ physical bias other ∨
      physical bias other + 8 ≤ physical bias loc := by
  have ne := mt (physical_eq ok left right).mp diff
  have lo := (aligned_word ok left a).1
  have hi := (aligned_word ok right b).1
  omega

/-- Interpret an untouched symbolic location using its initial raw word. -/
private def value (bias : Biases) (initial : Option Nat) : Option Target → Option Nat
  | none => initial
  | some t => some (address bias t)

private theorem stepwise (ok : Admissible names bias) (fit : Fits names ps)
    (inside : Inside names loc) (initial : Option Nat) (w : Words) (s : Store)
    (agree : w (physical bias loc) = value bias initial (s loc)) :
    emit bias w ps (physical bias loc) = value bias initial (install s ps loc) := by
  induction ps generalizing w s with
  | nil => exact agree
  | cons p ps ih =>
    rw [emit,install]
    apply ih (fun q mem => fit q (List.mem_cons_of_mem _ mem))
    by_cases same : loc = p.slot
    · simp [same,DsoCall.relocate,value,address]
    · have diff := mt (physical_eq ok inside (fit p (by simp))).mp same
      rw [DsoCall.relocate,if_neg diff,if_neg same]
      exact agree

theorem agreement (ok : Admissible names bias) (fit : Fits names ps)
    (w : Words) (inside : Inside names loc) :
    emit bias w ps (physical bias loc) =
      match install (fun _ => none) ps loc with
      | some t => some (address bias t)
      | none => w (physical bias loc) := by
  have eq := stepwise ok fit inside (w (physical bias loc)) w (fun _ => none) rfl
  rw [eq]
  cases install (fun _ => none) ps loc <;> rfl

theorem frame (ok : Admissible names bias) (fit : Fits names ps)
    (w : Words) (inside : Inside names loc) (outside : loc ∉ ps.map Write.slot) :
    emit bias w ps (physical bias loc) = w (physical bias loc) := by
  rw [agreement ok fit w inside,RelayPatch.frame _ outside]

theorem installed (ok : Admissible names bias) (fit : Fits names ps)
    (w : Words) (unique : (ps.map Write.slot).Nodup) (mem : p ∈ ps) :
    emit bias w ps (physical bias p.slot) = some (address bias p.target) := by
  rw [agreement ok fit w (fit p mem),RelayPatch.installed _ unique mem]

/-- The concrete frame also holds at addresses outside the declared windows. -/
theorem raw_frame (bias : Biases) (w : Words) (a : Nat)
    (outside : ∀ p ∈ ps, a ≠ physical bias p.slot) : emit bias w ps a = w a := by
  induction ps generalizing w with
  | nil => rfl
  | cons p ps ih =>
    rw [emit,ih _ (fun q mem => outside q (List.mem_cons_of_mem _ mem)),
      DsoCall.relocate,if_neg (outside p (by simp))]

/-- Agreement on the object-relative stores implies equality on the
whole concrete word map, including locations outside the footprint. -/
theorem emit_eq {qs : List Write} (ok : Admissible names bias)
    (left : Fits names ps) (right : Fits names qs) (w : Words)
    (same : install (fun _ => none) ps = install (fun _ => none) qs) :
    emit bias w ps = emit bias w qs := by
  funext a
  by_cases hit : ∃ loc, Inside names loc ∧ physical bias loc = a
  · obtain ⟨loc,inside,rfl⟩ := hit
    rw [agreement ok left w inside,agreement ok right w inside,same]
  · rw [raw_frame _ _ _ (fun p h eq => hit ⟨_,left p h,eq.symm⟩),
        raw_frame _ _ _ (fun q h eq => hit ⟨_,right q h,eq.symm⟩)]

variable {ts : List Target} {rs ss : List RelayPatch.Request}
  {r : RelayPatch.Request} {qs : List Write}

theorem confluent (ok : Admissible names bias) (fit : Fits names ps) (w : Words)
    (left : RelayPatch.Plan ts rs ps) (right : RelayPatch.Plan ts ss qs)
    (unique : (rs.map RelayPatch.Request.slot).Nodup) (perm : rs.Perm ss) :
    emit bias w ps = emit bias w qs := by
  refine emit_eq ok fit ?_ w (RelayPatch.confluent left right unique perm _)
  intro q h
  have mem : q.slot ∈ qs.map Write.slot := List.mem_map_of_mem _ h
  rw [right.slots,← (perm.map _).mem_iff,← left.slots] at mem
  obtain ⟨p,member,same⟩ := List.mem_map.mp mem
  rw [← same]
  exact fit p member

/-- A failed lookup leaves its own word and every subsequent word
untouched. Earlier writes retain their relocated target addresses. -/
theorem partial_state (ok : Admissible names bias)
    (fit : ∀ x ∈ rs, Inside names x.slot) (w : Words)
    (err : RelayPatch.commit ts rs = (ps,some r))
    (unique : (rs.map RelayPatch.Request.slot).Nodup) :
    ∃ pre post, rs = pre ++ r :: post ∧ RelayPatch.Plan ts pre ps ∧
      RelayPatch.Missing ts r ∧
      (∀ p ∈ ps, emit bias w ps (physical bias p.slot) = some (address bias p.target)) ∧
      ∀ x ∈ r :: post, emit bias w ps (physical bias x.slot) = w (physical bias x.slot) := by
  obtain ⟨pre,post,rfl,plan,miss,prior,later⟩ :=
    RelayPatch.partial_state err unique (fun _ => none)
  have hits : Fits names ps := by
    intro p h
    have mem := List.mem_map_of_mem Write.request h
    rw [plan.1] at mem
    exact fit p.request (List.mem_append_left _ mem)
  refine ⟨pre,post,rfl,plan,miss,?_,?_⟩
  · intro p h
    rw [agreement ok hits w (hits p h),prior p h]
  · intro x h
    rw [agreement ok hits w (fit x (List.mem_append_right _ h)),later x h]

/-- Pack libraries in order of first mention. Repeated names share a
mapping and distinct names cannot obtain the same position. -/
def position (x : Bytes) : List Bytes → Nat
  | [] => 0
  | y :: ys => if x = y then 0 else position x ys + 1

private theorem position_spec {x : Bytes} (mem : x ∈ names) :
    position x names < names.length ∧ names[position x names]? = some x := by
  induction names with
  | nil => cases mem
  | cons y ys ih =>
    by_cases eq : x = y
    · simp [position,eq]
    · have tail := ih ((List.mem_cons.mp mem).resolve_left eq)
      simpa only [position,if_neg eq,List.length_cons,Nat.succ_lt_succ_iff,
        List.getElem?_cons_succ] using tail

def packed (names : List Bytes) (x : Bytes) := 0x402000 + 8192 * position x names

theorem packed_align (names : List Bytes) (x : Bytes) :
    packed names x % 8192 = 0 := by
  rw [packed,Nat.add_mul_mod_self_left]

theorem packed_admissible (bound : 0x402000 + 8192 * names.length ≤ 2^47) :
    Admissible names (packed names) := by
  constructor
  · intro x mem
    have pos := (position_spec mem).1
    have align := packed_align names x
    unfold DsoCall.Bias
    unfold packed at align ⊢
    omega
  · intro x a y b ne
    have different : position x names ≠ position y names := by
      intro eq
      have first := (position_spec a).2
      rw [eq,(position_spec b).2] at first
      exact ne (Option.some.inj first.symm)
    unfold packed
    omega

theorem admissible_exists (bound : 0x402000 + 8192 * names.length ≤ 2^47) :
    ∃ bias, Admissible names bias := ⟨_,packed_admissible bound⟩

end AbiLean.RelayAddress
