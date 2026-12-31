/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PackIndexing
import Std
import Std.Tactic.BVDecide

/- The boundary contract of a linked consumer with Linux x86-64 SysV/LP64
   providers. Raw addresses are compared as contractual identities, e.g. two
   names aliasing one object, not as ASLR-dependent virtual addresses. -/
namespace AbiLean.SysvBoundary

inductive Operation
  | load | bind | access | call | dispatch | protocol | value
  deriving DecidableEq, Repr

def operations : List Operation :=
  [.load, .bind, .access, .call, .dispatch, .protocol, .value]

theorem operation_bound : operations.length = 7 := rfl

theorem operation_complete (op : Operation) : op ∈ operations := by
  cases op <;> decide

/-- Observable parts of an ABI contact. The language-level contract chooses
    which contacts are observable. Indices, paths, sizes and observable
    values are parameters and may be unbounded. -/
inductive Slot
  | image | dependency | versionAdmission
  | name | version | bindingIdentity | bindingKind
  | address | extent | alignment | representation | aliasIdentity | tlsAddress
  | argument | result | stack | varargs | savedRegisters | controlState
  | virtualSlot | adjustment | constructionTable | memberPointer
  | lifetime | arrayCookie | guard | rtti | unwind | callback
  | compiledValue
  deriving DecidableEq, Repr

def Slot.operation : Slot → Operation
  | .image | .dependency | .versionAdmission => .load
  | .name | .version | .bindingIdentity | .bindingKind => .bind
  | .address | .extent | .alignment | .representation | .aliasIdentity | .tlsAddress => .access
  | .argument | .result | .stack | .varargs | .savedRegisters | .controlState => .call
  | .virtualSlot | .adjustment | .constructionTable | .memberPointer => .dispatch
  | .lifetime | .arrayCookie | .guard | .rtti | .unwind | .callback => .protocol
  | .compiledValue => .value

def slots : List Slot :=
  [.image, .dependency, .versionAdmission,
   .name, .version, .bindingIdentity, .bindingKind,
   .address, .extent, .alignment, .representation, .aliasIdentity, .tlsAddress,
   .argument, .result, .stack, .varargs, .savedRegisters, .controlState,
   .virtualSlot, .adjustment, .constructionTable, .memberPointer,
   .lifetime, .arrayCookie, .guard, .rtti, .unwind, .callback, .compiledValue]

theorem slot_bound : slots.length = 30 := rfl

theorem slot_complete (slot : Slot) : slot ∈ slots := by
  cases slot <;> decide

theorem every_operation_has_a_slot (op : Operation) :
    ∃ slot ∈ slots, slot.operation = op := by
  cases op
  · exact ⟨.image, slot_complete _, rfl⟩
  · exact ⟨.name, slot_complete _, rfl⟩
  · exact ⟨.address, slot_complete _, rfl⟩
  · exact ⟨.argument, slot_complete _, rfl⟩
  · exact ⟨.virtualSlot, slot_complete _, rfl⟩
  · exact ⟨.lifetime, slot_complete _, rfl⟩
  · exact ⟨.compiledValue, slot_complete _, rfl⟩

/-- A contact carries the full request and history. The history lets the same
    step model repeated calls and context-dependent runtime protocols. -/
structure Request (Input : Type) where
  slot : Slot
  input : Input

abbrev Boundary (Input Output : Type) :=
  List (Request Input × Output) → Request Input → Output

inductive Consumer (Input Output Result : Type)
  | done (result : Result)
  | next (request : Request Input) (resume : Output → Consumer Input Output Result)

variable {Input Output Result : Type}

def run (provider : Boundary Input Output)
    (history : List (Request Input × Output)) :
    Nat → Consumer Input Output Result → Option Result
  | _, .done result => some result
  | 0, .next _ _ => none
  | fuel + 1, .next request resume =>
    let answer := provider history request
    run provider ((request, answer) :: history) fuel (resume answer)

/-- A reachable mismatch at a contact, after a prefix shared by both runs. -/
inductive FirstMismatch (old new : Boundary Input Output) :
    List (Request Input × Output) → Nat → Consumer Input Output Result → Slot → Prop
  | here (different : old history request ≠ new history request) :
    FirstMismatch old new history (fuel + 1) (.next request resume) request.slot
  | later (same : old history request = new history request)
      (rest : FirstMismatch old new ((request, old history request) :: history)
        fuel (resume (old history request)) slot) :
    FirstMismatch old new history (fuel + 1) (.next request resume) slot

/-- A different finite outcome requires a different reachable contact. The
    quantification is over arbitrary fuel, requests and consumer programs. -/
theorem first_mismatch (old new : Boundary Input Output)
    (history : List (Request Input × Output)) (fuel : Nat)
    (consumer : Consumer Input Output Result)
    (different : run old history fuel consumer ≠ run new history fuel consumer) :
    ∃ slot ∈ slots, FirstMismatch old new history fuel consumer slot := by
  induction fuel generalizing history consumer with
  | zero =>
    cases consumer <;> exact False.elim (different rfl)
  | succ fuel ih =>
    cases consumer with
    | done _ => exact False.elim (different rfl)
    | next request resume =>
      by_cases same : old history request = new history request
      · have rest :
          run old ((request, old history request) :: history) fuel
            (resume (old history request)) ≠
          run new ((request, old history request) :: history) fuel
            (resume (old history request)) := by
          intro h
          apply different
          simp only [run]
          rw [← same]
          exact h
        obtain ⟨slot, member, mismatch⟩ := ih _ _ rest
        exact ⟨slot, member, .later same mismatch⟩
      · exact ⟨request.slot, slot_complete request.slot, .here same⟩

/-- Runtime outcomes can differ only at one of the seven operations. The
    refinement to a slot is constructive for an actual divergent trace. -/
theorem operation_of_difference (old new : Boundary Input Output)
    (fuel : Nat) (consumer : Consumer Input Output Result)
    (different : run old [] fuel consumer ≠ run new [] fuel consumer) :
    ∃ op ∈ operations, ∃ slot ∈ slots, slot.operation = op ∧
        FirstMismatch old new [] fuel consumer slot := by
  obtain ⟨slot, member, mismatch⟩ := first_mismatch old new [] fuel consumer different
  exact ⟨slot.operation, operation_complete slot.operation, slot, member, rfl, mismatch⟩

/-- Pairwise agreement at each boundary operation preserves every finite
    result of a shared consumer, including refusal or exhaustion of fuel. -/
theorem compare_by_operation (old new : Boundary Input Output)
    (agree : ∀ op ∈ operations, ∀ history request, request.slot.operation = op →
      old history request = new history request)
    (history : List (Request Input × Output)) (fuel : Nat)
    (consumer : Consumer Input Output Result) :
    run old history fuel consumer = run new history fuel consumer := by
  induction fuel generalizing history consumer with
  | zero => cases consumer <;> rfl
  | succ fuel ih =>
    cases consumer with
    | done _ => rfl
    | next request resume =>
      have same := agree _ (operation_complete request.slot.operation) history request rfl
      simp only [run]
      rw [← same]
      exact ih _ _

/-- A profile partitions complete contact contexts, including their histories.
    Its representative map must preserve the observation in each build. -/
structure ContactPartition (Input : Type) (Key : Type) where
  keys : List Key
  classify : List (Request Input × Output) → Request Input → Key
  representative : Key → List (Request Input × Output) × Request Input
  exhaustive : ∀ history request, classify history request ∈ keys

theorem compare_by_representative {Key : Type}
    (partition : ContactPartition (Output := Output) Input Key)
    (old new : Boundary Input Output)
    (preserves : ∀ (provider : Boundary Input Output), provider = old ∨ provider = new →
      ∀ history request,
        let representative := partition.representative (partition.classify history request)
        provider history request = provider representative.1 representative.2)
    (agree : ∀ key ∈ partition.keys,
      let representative := partition.representative key
      old representative.1 representative.2 = new representative.1 representative.2)
    (history : List (Request Input × Output)) (fuel : Nat)
    (consumer : Consumer Input Output Result) :
    run old history fuel consumer = run new history fuel consumer := by
  apply compare_by_operation old new _ history fuel consumer
  intro _ _ previous request _
  exact (preserves old (.inl rfl) previous request).trans
    ((agree _ (partition.exhaustive previous request)).trans
      (preserves new (.inr rfl) previous request).symm)

/-- Exact diagnostics can be computed from an evidence level precisely when
    each fiber of that level has a single diagnostic, including its text. -/
theorem diagnostic_factors_iff {BuildPair Evidence Diagnostic : Type}
    (collect : BuildPair → Evidence) (diagnostic : BuildPair → Diagnostic)
    (default : Diagnostic) :
    (∃ checker : Evidence → Diagnostic, ∀ pair, checker (collect pair) = diagnostic pair) ↔
    ∀ a b, collect a = collect b → diagnostic a = diagnostic b := by
  constructor
  · rintro ⟨checker, exactResult⟩ a b same
    rw [← exactResult a, ← exactResult b, same]
  · intro invariant
    classical
    refine ⟨fun evidence => if h : ∃ pair, collect pair = evidence then
      diagnostic (Classical.choose h) else default, ?_⟩
    intro pair
    dsimp only
    have present : ∃ candidate, collect candidate = collect pair := ⟨pair, rfl⟩
    rw [dif_pos present]
    exact invariant _ _ (Classical.choose_spec present)

/-- A deterministic execution behind the observed ABI boundary. A refinement
    must match the reply and preserve the relation after updating concrete
    state and appending the contact to the observation history. -/
def runMachine {State : Type}
    (step : State → Request Input → State × Output) (state : State) :
    Nat → Consumer Input Output Result → Option Result
  | _, .done result => some result
  | 0, .next _ _ => none
  | fuel + 1, .next request resume =>
    let (nextState, answer) := step state request
    runMachine step nextState fuel (resume answer)

theorem runMachine_refines {State : Type}
    (step : State → Request Input → State × Output)
    (provider : Boundary Input Output)
    (related : State → List (Request Input × Output) → Prop)
    (soundStep : ∀ state history, related state history → ∀ request,
      (step state request).2 = provider history request ∧
      related (step state request).1 ((request, provider history request) :: history))
    (state : State) (history : List (Request Input × Output))
    (initial : related state history) (fuel : Nat)
    (consumer : Consumer Input Output Result) :
    runMachine step state fuel consumer = run provider history fuel consumer := by
  induction fuel generalizing state history consumer with
  | zero => cases consumer <;> rfl
  | succ fuel ih =>
    cases consumer with
    | done _ => rfl
    | next request resume =>
      obtain ⟨answer, preserved⟩ := soundStep state history initial request
      simp only [runMachine, run, answer]
      exact ih _ _ preserved _

/-- In the model any one slot can differ while every other slot agrees.
    This is a separation result for the model, not a claim about which
    individual changes a native compiler can generate in isolation. -/
theorem slots_independent (slot : Slot) :
    ∃ old new : Boundary Unit Bool,
      (∀ history request, request.slot ≠ slot → old history request = new history request) ∧
      ∃ consumer : Consumer Unit Bool Bool, run old [] 1 consumer ≠ run new [] 1 consumer := by
  refine ⟨fun _ _ => false, fun _ request => decide (request.slot = slot), ?_, ?_⟩
  · intro _ _ h
    simp [h]
  · refine ⟨.next ⟨slot, ()⟩ .done, ?_⟩
    simp [run]

private def above : List Nat → Nat
  | [] => 0
  | i :: rest => max (i + 1) (above rest)

private theorem below_above {i : Nat} {checked : List Nat} (member : i ∈ checked) :
    i < above checked := by
  induction checked with
  | nil => cases member
  | cons j rest ih =>
    rcases List.mem_cons.mp member with equal | later
    · subst j
      exact Nat.lt_of_lt_of_le (Nat.lt_succ_self _) (Nat.le_max_left _ _)
    · exact Nat.lt_of_lt_of_le (ih later) (Nat.le_max_right _ _)

private def query (i : Nat) : Consumer Nat Bool Bool :=
  .next ⟨.address, i⟩ .done

/-- Even one slot with unbounded requests admits a defect beyond any finite
    list of tested arguments when the provider's responses are unrestricted. -/
theorem finite_requests_do_not_bound_tests (checked : List Nat) :
    ∃ old new : Boundary Nat Bool,
      (∀ i ∈ checked, run old [] 1 (query i) = run new [] 1 (query i)) ∧
      ∃ i, run old [] 1 (query i) ≠ run new [] 1 (query i) := by
  refine ⟨fun _ _ => false, fun _ request => decide (request.input = above checked), ?_, ?_⟩
  · intro i member
    simp [run, query, Nat.ne_of_lt (below_above member)]
  · exact ⟨above checked, by simp [run, query]⟩

/-- A decoded leaf reaches RET with its entry stack address. RET itself
    consumes the return address on both sides. Only its extra pop is observed. -/
structure ReturnEffect where
  overwritesRBX : Bool := false
  extraStackPop : Nat := 0
  mxcsrXor : BitVec 16 := 0
  x87Xor : BitVec 16 := 0
  directionFlag : Bool := false

/-- Only bits 6–15 of MXCSR are preserved by the calling convention. -/
def mxcsrControl (word : BitVec 16) : BitVec 16 := word &&& 0xffc0

theorem mxcsr_delta_exact (entry delta : BitVec 16) :
    mxcsrControl (entry ^^^ delta) = mxcsrControl entry ↔ mxcsrControl delta = 0 := by
  unfold mxcsrControl
  bv_decide

theorem x87_delta_exact (entry delta : BitVec 16) :
    entry ^^^ delta = entry ↔ delta = 0 := by
  bv_decide

def returnMask (effect : ReturnEffect) : Nat :=
  (if effect.overwritesRBX then 1 else 0) +
  (if effect.extraStackPop != 0 then 2 else 0) +
  (if mxcsrControl effect.mxcsrXor != 0 then 4 else 0) +
  (if effect.x87Xor != 0 then 8 else 0) +
  (if effect.directionFlag then 16 else 0)

def returnRegression (old replacement : Option Nat) : Bool :=
  match old, replacement with
  | some 0, some mask => mask != 0
  | _, _ => false

theorem returnMask_bound (effect : ReturnEffect) : returnMask effect < 32 := by
  unfold returnMask
  split <;> split <;> split <;> split <;> split <;> decide

/-- A representative for each possible set of the five modeled violations. -/
def returnRepresentative (mask : Fin 32) : ReturnEffect :=
  { overwritesRBX := mask.val.testBit 0
    extraStackPop := if mask.val.testBit 1 then 8 else 0
    mxcsrXor := if mask.val.testBit 2 then 0x2000 else 0
    x87Xor := if mask.val.testBit 3 then 0x400 else 0
    directionFlag := mask.val.testBit 4 }

theorem returnRepresentative_exact :
    ∀ mask : Fin 32, returnMask (returnRepresentative mask) = mask.val := by decide

theorem returnRepresentative_complete (effect : ReturnEffect) :
    ∃ mask : Fin 32, returnMask (returnRepresentative mask) = returnMask effect :=
  ⟨⟨returnMask effect, returnMask_bound effect⟩, returnRepresentative_exact _⟩

/-- Retaining exact violation sets requires at least one representative for
    each mask. This lower bound is on distinct observations, not CLI runs. -/
theorem returnRepresentatives_minimal (samples : List ReturnEffect)
    (covers : ∀ effect, returnMask effect ∈ samples.map returnMask) :
    32 ≤ samples.length := by
  have bound := PackIndexing.required_length (List.range 32) (samples.map returnMask)
    (List.nodup_range 32) (by
      intro key member
      let mask : Fin 32 := ⟨key, List.mem_range.mp member⟩
      have present := covers (returnRepresentative mask)
      rw [returnRepresentative_exact] at present
      exact present)
  simpa using bound

example : returnMask {} = 0 := by decide
example : returnMask { mxcsrXor := 0x20 } = 0 := by decide
example : returnRegression none (some 16) = false := by decide
example : returnRegression (some 0) none = false := by decide


/- AMD64 psABI §3.2.1. Each bit denotes a nonzero incoming register, in
    RBX, RBP, R12, R13, R14, R15 order. A written register is zeroed.
    Saved registers are pushed before writes and popped in reverse order. -/
namespace SavedGpr

abbrev Mask := BitVec 6

structure Program where
  writes : Mask
  saved : Mask

def execute (p : Program) (entry : Mask) : Mask :=
  (entry &&& p.saved) ||| ((entry &&& ~~~p.writes) &&& ~~~p.saved)

def key (p : Program) : Mask := p.writes &&& ~~~p.saved

def representative (k : Mask) : Program := ⟨k, 0⟩

theorem normal (p : Program) (entry : Mask) :
    execute p entry = execute (representative (key p)) entry := by
  simp only [execute, representative, key]
  bv_decide

theorem witness (p : Program) :
    (execute p 63 ^^^ 63) = key p := by
  unfold execute key
  bv_decide

theorem regression (p : Program) :
    (∃ entry, execute p entry ≠ entry) ↔ key p ≠ 0 := by
  constructor
  · rintro ⟨entry, h⟩ he
    rw [normal, he] at h
    unfold execute representative at h
    bv_decide
  · intro h
    refine ⟨63, ?_⟩
    have eq := witness p
    bv_decide

def labels (k : Mask) : String :=
  String.intercalate ", " <|
    (["RBX", "RBP", "R12", "R13", "R14", "R15"].enum.filterMap fun (i, r) =>
      if k.getLsbD i then some r else none)

abbrev Finding := String × String × String × String × String

def diagnostic (symbol : String) (p : Program) : Bool × Option Finding :=
  let k := execute p 63 ^^^ 63
  if k = 0 then (false, none)
  else (true, some ("sysv_return_state_violated", symbol, "ABI state preserved",
    labels k, s!"SysV return state no longer preserved by {symbol}: {labels k}"))

theorem exactDiagnostic (symbol : String) (p : Program) :
    diagnostic symbol p = diagnostic symbol (representative (key p)) := by
  unfold diagnostic
  rw [normal p]

def keys := (List.range 64).map (BitVec.ofNat 6)

theorem complete (p : Program) : key p ∈ keys := by
  exact List.mem_map.mpr ⟨(key p).toNat, List.mem_range.mpr (key p).isLt, by simp⟩

/-- If the observation discards the body, both sides have identical export
    names and sizes. Holding either side fixed cannot determine regression. -/
def breaks (old new : Program) := decide (key old = 0 ∧ key new ≠ 0)

theorem needBoth :
    let ok := representative 0
    let bad := representative 1
    breaks ok bad ≠ breaks ok ok ∧ breaks ok bad ≠ breaks bad bad := by decide

end SavedGpr
end AbiLean.SysvBoundary

namespace AbiLean.SysvBoundary.VersionedTls

/- The two V1 definitions are resolved through the same local handle.
   A block is indexed by namespace and thread. The version and spelling
   are fixed, while the offset and initial value may vary across builds. -/
structure Build where
  counter : Nat
  mirror : Nat
  seed : Nat

abbrev Block := Nat × Nat
abbrev Address := Block × Nat
abbrev Store := Address → Nat

def same (b : Build) := decide (b.counter = b.mirror)

def write (m : Store) (a : Address) (v : Nat) : Store :=
  fun x => if x = a then v else m x

structure State where
  memory : Store
  ready : Block → Bool

def touch (b : Build) (k : Block) (s : State) : State :=
  if s.ready k then s else
    ⟨write s.memory (k, b.counter) b.seed, fun x => decide (x = k) || s.ready x⟩

theorem isolated (b : Build) (s : State) (k j : Block) (ne : j ≠ k) (i : Nat) :
    (touch b k s).memory (j, i) = s.memory (j, i) ∧
    (touch b k s).ready j = s.ready j := by
  unfold touch
  split <;> simp [write, ne]

theorem first_use (b : Build) (s : State) (k : Block) (fresh : s.ready k = false) :
    (touch b k s).memory (k, b.mirror) =
      if same b then b.seed else s.memory (k, b.mirror) := by
  simp [touch, fresh, write, same, eq_comm]

theorem retry (b : Build) (s : State) (k : Block) (value : Nat) :
    let ready := touch b k s
    let changed := { ready with memory := write ready.memory (k, b.counter) value }
    touch b k changed = changed := by
  have h : (touch b k s).ready k = true := by
    unfold touch
    split <;> simp_all
  dsimp only
  rw [touch]
  exact if_pos h

def sample (shared : Bool) : Build := ⟨0, if shared then 0 else 4, 7⟩

theorem normal (b : Build) : same (sample (same b)) = same b := by
  generalize same b = k
  cases k <;> decide

abbrev Finding := String × String × String × String × String

def finding (symbol : String) (l r : Bool) : Finding :=
  let group := "counter@V1, mirror@V1"
  let x := if l then group else symbol
  let y := if r then group else symbol
  ("exported_object_alias_changed", symbol, x, y,
    s!"Exported object storage aliases changed for {symbol} ({x} → {y})")

def report (a b : Build) : Bool × List Finding :=
  if same a = same b then (false, [])
  else (true, ["counter@V1", "mirror@V1"].map fun n => finding n (same a) (same b))

theorem reduction (a b : Build) :
    report (sample (same a)) (sample (same b)) = report a b := by
  simp only [report, normal]

theorem needBoth :
    let a := sample true
    let b := sample false
    (report a b).1 ≠ (report a a).1 ∧ (report a b).1 ≠ (report b b).1 := by decide

end AbiLean.SysvBoundary.VersionedTls

namespace AbiLean.SysvBoundary.JointReturn

/- RBX is supplied by the GPR program. The other four effects occupy
   bits 1 through 4 of the original return mask. -/
abbrev Leaf := SavedGpr.Program × ReturnEffect

def mask (p : Leaf) : Nat :=
  let g := (SavedGpr.execute p.1 63 ^^^ 63).toNat
  g % 2 + 2 * (returnMask p.2 / 2) + 32 * (g / 2)

theorem bound (p : Leaf) : mask p < 1024 := by
  have h := (SavedGpr.execute p.1 63 ^^^ 63).isLt
  change _ < 64 at h
  have := returnMask_bound p.2
  simp only [mask]
  omega

def sample (i : Fin 1024) : Leaf :=
  (SavedGpr.representative (BitVec.ofNat 6 (i.val % 2 + 2 * (i.val / 32))),
    returnRepresentative ⟨i.val % 32, by omega⟩)

private theorem canonical (k : SavedGpr.Mask) : SavedGpr.key (SavedGpr.representative k) = k := by
  change k &&& ~~~(0 : BitVec 6) = k
  rw [show ~~~(0 : BitVec 6) = BitVec.allOnes 6 by decide, BitVec.and_allOnes]

theorem exactMask (i : Fin 1024) : mask (sample i) = i.val := by
  simp only [mask, sample, SavedGpr.witness, canonical,
    returnRepresentative_exact, BitVec.toNat_ofNat]
  change (_ % 64 % 2 + _ + 32 * (_ % 64 / 2)) = _
  omega

def labels (k : Nat) : String :=
  String.intercalate ", " <|
    (["RBX", "RSP", "MXCSR control bits", "x87 control word", "direction flag (DF)",
      "RBP", "R12", "R13", "R14", "R15"].enum.filterMap fun (i, r) =>
      if k.testBit i then some r else none)

def report (sym : String) (old new : Leaf) : Bool × Option SavedGpr.Finding :=
  if returnRegression (some (mask old)) (some (mask new)) then
    (true, some ("sysv_return_state_violated", sym, "ABI state preserved",
      labels (mask new), s!"SysV return state no longer preserved by {sym}: {labels (mask new)}"))
  else (false, none)

theorem reduction (sym : String) (old new : Leaf) :
    report sym old new =
      report sym (sample ⟨mask old, bound old⟩) (sample ⟨mask new, bound new⟩) := by
  simp only [report, exactMask]

theorem needBoth :
    let ok := sample 0
    let bad := sample 1023
    (report "" ok bad).1 ≠ (report "" ok ok).1 ∧
      (report "" ok bad).1 ≠ (report "" bad bad).1 := by decide

theorem minimum_masks (selected : List Leaf)
    (covers : ∀ p, mask p ∈ selected.map mask) :
    1024 ≤ selected.length := by
  have h := PackIndexing.required_length (List.range 1024) (selected.map mask)
    (List.nodup_range 1024) (by
      intro k hk
      have key := covers (sample ⟨k, List.mem_range.mp hk⟩)
      rw [exactMask] at key
      exact key)
  simpa using h

end AbiLean.SysvBoundary.JointReturn
