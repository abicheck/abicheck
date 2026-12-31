/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvAggregateClassification
import AbiLean.SysvBoundary
import AbiLean.HiddenContracts

/- AMD64 psABI §3.2.3. One signed C int or long in RDI, with signed
   long result. The observation is the argument decoded at entry, before
   any computation in the body. An identity provider exposes it in RAX. -/
namespace AbiLean.SysvIntegerExcess

abbrev Half := Fin 4294967296
abbrev Word := Fin 18446744073709551616

def join (low high : Half) : Word :=
  ⟨low.val + 4294967296 * high.val, by omega⟩

theorem all_words (w : Word) : ∃ low high, join low high = w := by
  refine ⟨⟨w.val % 4294967296, by omega⟩, ⟨w.val / 4294967296, by omega⟩, ?_⟩
  apply Fin.ext
  simp only [join]
  omega

def narrow (w : Word) : Int :=
  let n := w.val % 4294967296
  if n < 2147483648 then n else (n : Int) - 4294967296

def wide (w : Word) : Int :=
  if w.val < 9223372036854775808 then w.val else (w.val : Int) - 18446744073709551616

def upper (w : Word) := w.val / 4294967296

def canonical (w : Word) : Nat :=
  if w.val % 4294967296 < 2147483648 then 0 else 4294967295

theorem excess_unobserved (low a b : Half) :
    narrow (join low a) = narrow (join low b) := by
  simp only [narrow, join]
  have h (k : Half) : (low.val + 4294967296 * k.val) % 4294967296 = low.val := by omega
  simp only [h]

/-- Every old int value may be carried with any of the 2^32 upper halves. -/
theorem every_int (x : Int) (lo : -2147483648 ≤ x) (hi : x < 2147483648)
    (h : Half) : ∃ w, narrow w = x ∧ upper w = h.val := by
  let low : Half := ⟨if x < 0 then (x + 4294967296).toNat else x.toNat, by split <;> omega⟩
  refine ⟨join low h, ?_, ?_⟩
  · simp only [narrow, join, low]
    split <;> split <;> omega
  · simp only [upper, join]
    split <;> omega

theorem every_long (x : Int) (lo : -9223372036854775808 ≤ x) (hi : x < 9223372036854775808) :
    ∃ w, wide w = x := by
  refine ⟨⟨if x < 0 then (x + 18446744073709551616).toNat else x.toNat, by split <;> omega⟩, ?_⟩
  simp only [wide]
  split <;> split <;> omega

theorem decoded_ranges (w : Word) :
    -2147483648 ≤ narrow w ∧ narrow w < 2147483648 ∧
    -9223372036854775808 ≤ wide w ∧ wide w < 9223372036854775808 := by
  simp only [narrow, wide]
  split <;> split <;> omega

theorem sign_extension_iff (w : Word) :
    narrow w = wide w ↔ upper w = canonical w := by
  simp only [narrow, wide, upper, canonical]
  split <;> split <;> omega

theorem fits_iff (w : Word) :
    narrow w = wide w ↔ -2147483648 ≤ wide w ∧ wide w < 2147483648 := by
  simp only [narrow, wide]
  split <;> split <;> omega

/-- Producer spellings visible in L1 reports on GCC and Clang. -/
inductive Param | i | l | li
  deriving DecidableEq
open Param

def spelling : Param → String | i => "int" | l => "long" | li => "long int"
def isInt (p : Param) := decide (p = i)
def readArg (p : Param) (w : Word) := if isInt p then narrow w else wide w

/-- Classification erases sign. Result bank slot 0 is RAX. Argument bank
    slot 0 is RDI. Neither the route nor the occupied words change. -/
def scalar (p : Param) : SysvAggregateClassification.Ty :=
  .scalar (if isInt p then .u32 else .u64)

theorem same_transport (p : Param) :
    SysvAggregateClassification.signature (.scalar .u64) [scalar p] =
      (some [.gp 0], [[.gp 0]], ⟨1,0,0⟩) := by
  cases p <;> decide

def breakAt (a b : Param) (w : Word) : Prop := readArg a w ≠ readArg b w

theorem break_at_iff (a b : Param) (w : Word) :
    breakAt a b w ↔ isInt a ≠ isInt b ∧ upper w ≠ canonical w := by
  cases a <;> cases b <;> simp [breakAt, readArg, isInt, ← sign_extension_iff, ne_comm]

def witness : Word := 4294967295
def control : Word := 18446744073709551615

theorem old_client (a b : Param) :
    (∃ w, breakAt a b w) ↔ isInt a ≠ isInt b := by
  constructor
  · rintro ⟨w, h⟩
    exact ((break_at_iff _ _ _).mp h).1
  · exact fun h => ⟨witness, (break_at_iff _ _ _).mpr ⟨h, by decide⟩⟩

/- Report schema 8.0 constants, including presentation and stable IDs,
   are measured fixtures. No property of the ID algorithm is assumed. -/
def findingId : Param → Param → String
  | i, l => "325bb8f434d46372"
  | i, li => "b07ca13eaba85182"
  | l, i => "b73c66da8676957b"
  | li, i => "5b268e2a72b2aba0"
  | _, _ => ""

def report (a b : Param) : List String :=
  if isInt a = isInt b then ["NO_CHANGE"] else
  ["BREAKING", "func_params_changed", "receive", "Parameters changed: receive",
   spelling a, spelling b, "null", "breaking", "modified", "function",
   findingId a b, if isInt a then "8fff7c335ad9a91b" else "7231557641c0c338",
   "recompile_and_relink_required", "artifact_proven",
   "Callers push arguments with the old layout; callee reads wrong data from stack/registers.",
   "Keep the old signature exported and add the new one under a different name, or bump the SONAME.",
   "unknown", "IN_CONTRACT", "export_root_membership", "complete", "EVALUATED",
   "BREAKING", "4", "export_table:old"]

theorem verdict_exact (a b : Param) :
    (report a b).head? = some "BREAKING" ↔ ∃ w, breakAt a b w := by
  rw [old_client]
  unfold report
  split <;> simp_all

/-- A one-contact client observes the received argument via a long echo.
    This is an argument mismatch. The result type remains fixed. -/
def provider (p : Param) : SysvBoundary.Boundary Word Int :=
  fun _ req => if req.slot = .argument then readArg p req.input else 0

def caller (w : Word) : SysvBoundary.Consumer Word Int Int :=
  .next ⟨.argument, w⟩ .done

theorem first_contact (a b : Param) (w : Word) (h : breakAt a b w) :
    SysvBoundary.FirstMismatch (provider a) (provider b) [] 1 (caller w) .argument := by
  exact .here h

theorem verdict_execution_iff (a b : Param) :
    (report a b).head? = some "BREAKING" ↔
    ∃ w, SysvBoundary.run (provider a) [] 1 (caller w) ≠
      SysvBoundary.run (provider b) [] 1 (caller w) := by
  rw [verdict_exact]
  simp [breakAt, caller, provider, SysvBoundary.run]

abbrev Scenario := Param × Param × Word
def outcome (s : Scenario) :=
  (report s.1 s.2.1, decide (readArg s.1 s.2.2 ≠ readArg s.2.1 s.2.2))

def sample (w : Word) := if upper w = canonical w then control else witness

theorem sample_exact (w : Word) :
    upper (sample w) = canonical (sample w) ↔ upper w = canonical w := by
  unfold sample
  split
  · exact iff_of_true (by decide) (by assumption)
  · exact iff_of_false (by decide) (by assumption)

def basis : List Scenario :=
  [(i,i,control), (i,l,control), (i,l,witness), (i,li,control), (i,li,witness),
   (l,i,control), (l,i,witness), (li,i,control), (li,i,witness)]

def representative (s : Scenario) : Scenario :=
  if isInt s.1 = isInt s.2.1 then (i,i,control) else (s.1,s.2.1,sample s.2.2)

theorem representative_mem (s : Scenario) : representative s ∈ basis := by
  rcases s with ⟨a,b,w⟩
  by_cases h : upper w = canonical w <;> cases a <;> cases b <;>
    simp [representative, basis, isInt, sample, h]

private theorem diff (a b : Param) (w : Word) :
    decide (readArg a w ≠ readArg b w) = true ↔
      isInt a ≠ isInt b ∧ upper w ≠ canonical w :=
  decide_eq_true_iff.trans (break_at_iff _ _ _)

theorem preserves (s : Scenario) : outcome (representative s) = outcome s := by
  rcases s with ⟨a,b,w⟩
  simp only [representative, outcome]
  split
  · rename_i same
    apply Prod.ext
    · simp [report, same]
    · apply Bool.eq_iff_iff.mpr
      simp [readArg, same]
  · apply Prod.ext
    · rfl
    · apply Bool.eq_iff_iff.mpr
      simp only [diff, ne_eq, sample_exact]

theorem minimum (suite : List Scenario)
    (cover : ∀ s, outcome s ∈ suite.map outcome) : 9 ≤ suite.length := by
  have unique : (basis.map outcome).Nodup := by decide
  have sub : basis.map outcome ⊆ suite.map outcome := by
    intro row h
    obtain ⟨s, _, rfl⟩ := List.mem_map.mp h
    exact cover s
  simpa [basis] using PackIndexing.required_length _ _ unique sub

def pairs : List (Param × Param) := [i,l,li].flatMap fun a => [i,l,li].map (fun b => (a,b))

theorem all_pairs (a b : Param) : (a,b) ∈ pairs := by cases a <;> cases b <;> decide

def reports := [(i,i), (i,l), (i,li), (l,i), (li,i)].map (fun p => report p.1 p.2)

theorem reports_cover (a b : Param) : report a b ∈ reports := by cases a <;> cases b <;> decide

theorem minimum_reports (suite : List (Param × Param))
    (cover : ∀ a b, report a b ∈ suite.map (fun p => report p.1 p.2)) : 5 ≤ suite.length := by
  have unique : reports.Nodup := by decide
  have sub : reports ⊆ suite.map (fun p => report p.1 p.2) := by
    intro row h
    obtain ⟨s, _, rfl⟩ := List.mem_map.mp h
    exact cover s.1 s.2
  simpa [reports] using PackIndexing.required_length _ _ unique sub

/-- A type fact may be erased independently on either side. This view
    omits code bytes and all accidental build identifiers. -/
def view (left right : Bool) (p : Param × Param) :=
  (if left then some p.1 else none, if right then some p.2 else none)

theorem evidence_iff (left right : Bool) :
    (∃ check : Option Param × Option Param → List String,
      ∀ p, check (view left right p) = report p.1 p.2) ↔ left = true ∧ right = true := by
  constructor
  · rintro ⟨check, agrees⟩
    constructor
    · cases left with
      | true => rfl
      | false =>
        have bad : report i i = report l i :=
          (agrees (i,i)).symm.trans (agrees (l,i))
        exact False.elim ((by decide : report i i ≠ report l i) bad)
    · cases right with
      | true => rfl
      | false =>
        have bad : report i i = report i l :=
          (agrees (i,i)).symm.trans (agrees (i,l))
        exact False.elim ((by decide : report i i ≠ report i l) bad)
  · rintro ⟨rfl,rfl⟩
    exact ⟨fun (a,b) => report (a.getD i) (b.getD i), fun _ => rfl⟩

theorem verdict_evidence_iff (left right : Bool) :
    HiddenContracts.Exact (view left right) (fun (a,b) => isInt a != isInt b) ↔
    left = true ∧ right = true := by
  constructor
  · intro h
    constructor
    · cases left with
      | true => rfl
      | false => cases h.same_label (i,i) (l,i) rfl
    · cases right with
      | true => rfl
      | false => cases h.same_label (i,i) (i,l) rfl
  · rintro ⟨rfl,rfl⟩
    exact ⟨fun (a,b) => isInt (a.getD i) != isInt (b.getD i), fun _ => rfl⟩

def replay : List Scenario :=
  pairs.flatMap fun (a,b) => [(a,b,control), (a,b,witness)]

theorem replay_basis : replay.filter (fun s => decide (s ∈ basis)) = basis := by decide

theorem matrix_size : replay.length = 18 ∧ basis.length = 9 ∧ reports.length = 5 := by decide

def exportRows : IO Unit := do
  for (a,b,w) in replay do
    IO.println (String.intercalate "\t" ([spelling a, spelling b, toString w.val,
      toString (readArg a w), toString (readArg b w),
      if (a,b,w) ∈ basis then "basis" else "extra"] ++ report a b))

end AbiLean.SysvIntegerExcess
