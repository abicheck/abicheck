/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvBoundary

/- P3 × P6. A straight-line SysV leaf starts with DF clear and in x87 mode.
   Only the register forms of MMX instructions belong to this fragment.
   The 96-byte bound includes the first RET and all unused trailing bytes. -/
namespace AbiLean.SysvModeBytes

open SysvBoundary

abbrev Byte := Fin 256
abbrev Bytes := List Byte

def mmxOpcode (b : Byte) : Prop := b = 0xef ∨ b = 0x6f ∨ b = 0x7f
instance (b : Byte) : Decidable (mmxOpcode b) := by unfold mmxOpcode; infer_instance

inductive Op where
  | nop | std | cld | emms
  | mmx (opcode modrm : Byte) (valid : mmxOpcode opcode) (reg : 0xc0 ≤ modrm)

def emit : Op → Bytes
  | .nop => [0x90]
  | .std => [0xfd]
  | .cld => [0xfc]
  | .emms => [0x0f, 0x77]
  | .mmx op m _ _ => [0x0f, op, m]

def encode : List Op → Bytes → Bytes
  | [], tail => 0xc3 :: tail
  | op :: ops, tail => emit op ++ encode ops tail

private def readEscaped : Bytes → Option (Op × Bytes)
  | [] => none
  | op :: rest =>
    if op = 0x77 then some (.emms, rest) else
    match rest with
    | [] => none
    | m :: tail =>
      if h : mmxOpcode op ∧ 0xc0 ≤ m then some (.mmx op m h.1 h.2, tail)
      else none

private def readOp (b : Byte) (bs : Bytes) : Option (Op × Bytes) :=
  if b = 0x90 then some (.nop, bs)
  else if b = 0xfd then some (.std, bs)
  else if b = 0xfc then some (.cld, bs)
  else if b = 0x0f then readEscaped bs
  else none

private theorem read_sound {b : Byte} {bs rest : Bytes} {op : Op}
    (h : readOp b bs = some (op, rest)) : b :: bs = emit op ++ rest := by
  unfold readOp at h
  split at h
  · cases h; subst b; rfl
  split at h
  · cases h; subst b; rfl
  split at h
  · cases h; subst b; rfl
  split at h
  · subst b
    cases bs with
    | nil => contradiction
    | cons o tail =>
      simp only [readEscaped] at h
      split at h
      · cases h; subst o; rfl
      cases tail with
      | nil => contradiction
      | cons m t =>
        simp only at h
        split at h
        · cases h; rfl
        contradiction
  contradiction

/-- The fuel counts instructions. One byte per instruction suffices as
    a bound even when an operand is itself 0xc3. -/
private def parse : Nat → Bytes → Option (List Op × Bytes)
  | 0, _ => none
  | _ + 1, [] => none
  | n + 1, b :: bs =>
    if b = 0xc3 then some ([], bs) else
    match readOp b bs with
    | none => none
    | some (op, rest) =>
      (parse n rest).map fun (ops, tail) => (op :: ops, tail)

private theorem parse_step (n : Nat) (op : Op) (bs : Bytes) :
    parse (n + 1) (emit op ++ bs) =
      (parse n bs).map (fun p => (op :: p.1, p.2)) := by
  cases op with
  | mmx o m valid reg =>
    have hn : o ≠ 0x77 := by
      rcases valid with h | h | h <;> subst o <;> decide
    simp [emit, parse, readOp, readEscaped, hn, valid, reg]
  | _ => rfl

private theorem parse_complete (ops : List Op) (tail : Bytes) (n : Nat)
    (h : ops.length < n) : parse n (encode ops tail) = some (ops, tail) := by
  induction ops generalizing n with
  | nil => cases n <;> first | rfl | omega
  | cons op ops ih =>
    cases n with
    | zero => omega
    | succ n =>
      rw [encode, parse_step, ih n (by simp only [List.length_cons] at h; omega)]
      rfl

private theorem parse_sound {n : Nat} {bs tail : Bytes} {ops : List Op}
    (h : parse n bs = some (ops, tail)) : bs = encode ops tail := by
  induction n generalizing bs ops with
  | zero => contradiction
  | succ n ih =>
    cases bs with
    | nil => contradiction
    | cons b bs =>
      simp only [parse] at h
      split at h
      · cases h; subst b; rfl
      cases hr : readOp b bs with
      | none => simp [hr] at h
      | some p =>
        obtain ⟨op,rest⟩ := p
        cases hp : parse n rest with
        | none => simp [hr,hp] at h
        | some p =>
          obtain ⟨more,t⟩ := p
          simp only [hr, hp, Option.map_some, Option.some.injEq, Prod.mk.injEq] at h
          obtain ⟨rfl,rfl⟩ := h
          rw [read_sound hr, ih hp, encode]

def decode (bs : Bytes) :=
  if bs.length ≤ 96 then parse 96 bs else none

private theorem length_bound (ops : List Op) (tail : Bytes) :
    ops.length < (encode ops tail).length := by
  induction ops with
  | nil => simp [encode]
  | cons op ops ih =>
    have pos : 0 < (emit op).length := by cases op <;> simp [emit]
    rw [encode, List.length_append, List.length_cons]
    omega

/-- Exact characterization on arbitrary byte lists, including all rejected
    inputs. The unused suffix is recovered unchanged. -/
theorem decode_iff (bs tail : Bytes) (ops : List Op) :
    decode bs = some (ops, tail) ↔ bs.length ≤ 96 ∧ bs = encode ops tail := by
  unfold decode
  constructor
  · intro h
    split at h
    · exact ⟨by assumption, parse_sound h⟩
    contradiction
  · rintro ⟨short,rfl⟩
    rw [if_pos short]
    exact parse_complete _ _ _ (Nat.lt_of_lt_of_le (length_bound ..) short)

/-- A set DF and a dirty MMX mode are the two violations, in that order. -/
abbrev State := Bool × Bool

def step (s : State) : Op → State
  | .nop => s
  | .std => (true, s.2)
  | .cld => (false, s.2)
  | .emms => (s.1, false)
  | .mmx .. => (s.1, true)

def execute (ops : List Op) : State := ops.foldl step (false, false)

private def direction : Op → Option Bool
  | .std => some true
  | .cld => some false
  | _ => none

/-- All three MMX opcodes have the same tag-word effect as PXOR. -/
private def tag : Op → Option JointReturn.ModeOp
  | .emms => some .emms
  | .mmx .. => some .pxor
  | _ => none

/-- Independent traces discard every write to the other component. -/
def independent (ops : List Op) : State :=
  ((ops.filterMap direction).getLast?.getD false, JointReturn.dirty (ops.filterMap tag))

theorem execute_eq (ops : List Op) : execute ops = independent ops := by
  rw [← List.reverse_reverse ops]
  generalize ops.reverse = rev
  induction rev with
  | nil => rfl
  | cons op rev ih =>
    rw [List.reverse_cons]
    have h : execute (rev.reverse ++ [op]) = step (execute rev.reverse) op := by
      simp [execute, List.foldl_append]
    rw [h, ih]
    cases op <;> simp [step, independent, direction, tag, JointReturn.last_write]

def project (ops : List Op) : JointReturn.Leaf :=
  ((SavedGpr.representative 0, {directionFlag := (independent ops).1}), ops.filterMap tag)

def mask (s : State) : JointReturn.Bits :=
  (if s.1 then 16 else 0) + (if s.2 then 1024 else 0)

theorem project_exact (ops : List Op) :
    JointReturn.bits (project ops) = mask (execute ops) := by
  rw [execute_eq]
  unfold JointReturn.bits JointReturn.mask project independent mask
  simp only
  cases (ops.filterMap direction).getLast?.getD false <;>
    cases JointReturn.dirty (ops.filterMap tag) <;> decide

def observe (bs : Bytes) := (decode bs).map fun p => execute p.1

theorem observe_iff (bs : Bytes) (s : State) :
    observe bs = some s ↔ bs.length ≤ 96 ∧
      ∃ ops tail, bs = encode ops tail ∧ independent ops = s := by
  unfold observe
  constructor
  · intro h
    cases good : decode bs with
    | none => simp [good] at h
    | some p =>
      obtain ⟨ops,tail⟩ := p
      obtain ⟨size, eq⟩ := (decode_iff ..).mp good
      rw [good] at h
      exact ⟨size, ops, tail, eq, (execute_eq ops).symm.trans (Option.some.inj h)⟩
  · rintro ⟨size, ops, tail, eq, rfl⟩
    rw [(decode_iff bs tail ops).mpr ⟨size, eq⟩]
    exact congrArg some (execute_eq ops)

/-- Concrete representatives avoid giving a missing observation the same
    meaning as an observed return with both components preserved. -/
def representative : State → Bytes
  | (false, false) => [0xc3]
  | (true, false) => [0xfd, 0xc3]
  | (false, true) => [0x0f, 0xef, 0xc0, 0xc3]
  | (true, true) => [0xfd, 0x0f, 0xef, 0xc0, 0xc3]

theorem realizes (s : State) : observe (representative s) = some s := by
  rcases s with ⟨_|_, _|_⟩ <;> rfl

def states : List State :=
  [(false, false), (true, false), (false, true), (true, true)]

theorem exhausts (s : State) : s ∈ states := by
  rcases s with ⟨_|_, _|_⟩ <;> decide

def report (sym : String) (a b : State) := JointReturn.finding sym (mask a) (mask b)

def check (sym : String) (a b : Bytes) := do
  let old ← observe a
  let new ← observe b
  pure (report sym old new)

theorem check_representatives (sym : String) (a b : State) :
    check sym (representative a) (representative b) = some (report sym a b) := by
  simp [check, realizes]

theorem check_exact (sym : String) (a b : Bytes) (xs ys : List Op) (ta tb : Bytes)
    (ha : decode a = some (xs, ta)) (hb : decode b = some (ys, tb)) :
    check sym a b = some (JointReturn.report sym (project xs) (project ys)) := by
  simp [check, report, observe, ha, hb, JointReturn.report, project_exact]

theorem table_covers (sym : String) (a b : Bytes) (x y : State)
    (ha : observe a = some x) (hb : observe b = some y) :
    x ∈ states ∧ y ∈ states ∧
    check sym a b = check sym (representative x) (representative y) := by
  exact ⟨exhausts x, exhausts y, by simp [check, ha, hb, realizes]⟩

/-- Even if just the verdict is requested, two different masks cannot
    replace one another on either side of the comparison. -/
theorem separates (sym : String) (a b : State) (h : a ≠ b) :
    ∃ x, (report sym a x).1 ≠ (report sym b x).1 ∧
    ∃ y, (report sym y a).1 ≠ (report sym y b).1 := by
  have diff : (report sym a b).1 = true ∨ (report sym b a).1 = true := by
    rcases a with ⟨_|_, _|_⟩ <;> rcases b with ⟨_|_, _|_⟩ <;>
      first | exact (h rfl).elim | exact Or.inl rfl | exact Or.inr rfl
  have self (s : State) : (report sym s s).1 = false := by
    rcases s with ⟨_|_, _|_⟩ <;> rfl
  rcases diff with ab | ba
  · exact ⟨b, by rw [ab, self]; decide, a, by rw [ab, self]; decide⟩
  exact ⟨a, by rw [ba, self]; decide, b, by rw [ba, self]; decide⟩

theorem minimum_states (suite : List Bytes)
    (covers : ∀ bs s, observe bs = some s → some s ∈ suite.map observe) :
    4 ≤ suite.length := by
  have covered : states.map some ⊆ suite.map observe := by
    intro s hs
    obtain ⟨x, _, rfl⟩ := List.mem_map.mp hs
    exact covers _ _ (realizes x)
  have h := PackIndexing.required_length _ _ (by decide) covered
  simpa [states] using h

private def clean : State := (false, false)
private def df : State := (true, false)
private def mmx : State := (false, true)
private def both : State := (true, true)

/-- One silent comparison, three losses from a clean entry and two
    possible single losses when the old state was already dirty. -/
def pairs : List (State × State) :=
  [(clean, clean), (clean, df), (clean, mmx), (clean, both), (df, mmx), (mmx, df)]

def normalize (a b : State) : State × State :=
  let k := (b.1 && !a.1, b.2 && !a.2)
  if k = clean then (clean, clean) else (a, k)

theorem covers_reports (sym : String) (a b : State) :
    normalize a b ∈ pairs ∧
    report sym a b = report sym (normalize a b).1 (normalize a b).2 := by
  rcases a with ⟨_|_, _|_⟩ <;> rcases b with ⟨_|_, _|_⟩ <;>
    exact ⟨by decide, rfl⟩

theorem raw_reduction (sym : String) (a b : Bytes) (x y : State)
    (ha : observe a = some x) (hb : observe b = some y) :
    ∃ p ∈ pairs, check sym a b =
      check sym (representative p.1) (representative p.2) := by
  obtain ⟨mem, exactReport⟩ := covers_reports sym x y
  refine ⟨normalize x y, mem, ?_⟩
  rw [check_representatives, ← exactReport]
  simp [check, ha, hb]

/-- Project just the two rendered operands to prove distinguishability.
    Equality in covers_reports retains every field of the full finding. -/
private def operands (r : Bool × Option SavedGpr.Finding) :=
  r.2.map fun x => (x.2.2.1, x.2.2.2.1)

private def key (p : State × State) := operands (report "" p.1 p.2)

private theorem fixed_key (sym : String) (a b : State) :
    operands (report sym a b) = key (a, b) := by
  unfold key operands report JointReturn.finding
  simp only
  split <;> rfl

private theorem distinct_keys : (pairs.map key).Nodup := by decide

theorem distinct_reports (sym : String) :
    (pairs.map fun p => report sym p.1 p.2).Nodup := by
  have keys := distinct_keys
  unfold List.Nodup at keys ⊢
  rw [List.pairwise_map] at keys ⊢
  apply keys.imp
  intro p q h eq
  apply h
  have same := congrArg operands eq
  rw [fixed_key, fixed_key] at same
  exact same

theorem minimum_reports (sym : String) (suite : List (Bytes × Bytes))
    (covers : ∀ a b, ∃ p ∈ suite, check sym p.1 p.2 = some (report sym a b)) :
    6 ≤ suite.length := by
  let getKey (p : Bytes × Bytes) := (check sym p.1 p.2).bind operands
  have covered : pairs.map key ⊆ suite.map getKey := by
    intro k hk
    obtain ⟨⟨a,b⟩, _, rfl⟩ := List.mem_map.mp hk
    obtain ⟨p, mem, eq⟩ := covers a b
    refine List.mem_map.mpr ⟨p, mem, ?_⟩
    unfold getKey
    rw [eq]
    exact fixed_key sym a b
  have h := PackIndexing.required_length _ _ distinct_keys covered
  simpa [pairs] using h

/-- The lower bound also holds when coverage is stated entirely on byte
    strings. A malformed candidate cannot stand in for a silent comparison. -/
theorem minimum_raw_reports (sym : String) (suite : List (Bytes × Bytes))
    (covers : ∀ a b r, check sym a b = some r →
      ∃ p ∈ suite, check sym p.1 p.2 = some r) :
    6 ≤ suite.length := by
  apply minimum_reports sym
  intro a b
  exact covers _ _ _ (check_representatives sym a b)

theorem table_masks : states.map (fun s => (mask s).toNat) = [0, 16, 1024, 1040] := by
  decide

theorem sizes : states.length = 4 ∧ pairs.length = 6 := by decide

end AbiLean.SysvModeBytes
