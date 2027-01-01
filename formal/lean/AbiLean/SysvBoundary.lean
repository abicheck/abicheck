/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PackIndexing
import Std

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

theorem x87_delta_exact (entry delta : BitVec 16) :
    entry ^^^ delta = entry ↔ delta = 0 := by
  constructor
  · intro h
    calc
      delta = entry ^^^ (entry ^^^ delta) := by
        rw [← BitVec.xor_assoc, BitVec.xor_self, BitVec.zero_xor]
      _ = 0 := by rw [h, BitVec.xor_self]; rfl
  · rintro rfl
    exact BitVec.xor_zero

theorem mxcsr_delta_exact (entry delta : BitVec 16) :
    mxcsrControl (entry ^^^ delta) = mxcsrControl entry ↔ mxcsrControl delta = 0 := by
  suffices h : mxcsrControl (entry ^^^ delta) = mxcsrControl entry ^^^ mxcsrControl delta by
    rw [h, x87_delta_exact]
  apply BitVec.eq_of_getLsbD_eq
  intro i
  simp only [mxcsrControl, BitVec.getLsbD_and, BitVec.getLsbD_xor]
  cases (0xffc0 : BitVec 16).getLsbD i.val <;> simp

def returnMask (effect : ReturnEffect) : Nat :=
  (if effect.overwritesRBX then 1 else 0) +
  (if effect.extraStackPop != 0 then 2 else 0) +
  (if mxcsrControl effect.mxcsrXor != 0 then 4 else 0) +
  (if effect.x87Xor != 0 then 8 else 0) +
  (if effect.directionFlag then 16 else 0)

def returnRegression (old replacement : Option Nat) : Bool :=
  match old, replacement with
  | some oldMask, some mask => (mask &&& oldMask) != mask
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
  apply BitVec.eq_of_getLsbD_eq
  intro i
  simp only [execute, representative, key, BitVec.getLsbD_or, BitVec.getLsbD_and,
    BitVec.getLsbD_not, BitVec.getLsbD_zero, decide_eq_true i.isLt]
  cases p.saved.getLsbD i.val <;> cases p.writes.getLsbD i.val <;> simp

theorem witness (p : Program) :
    (execute p 63 ^^^ 63) = key p := by
  rw [normal, show (63 : Mask) = BitVec.allOnes 6 by decide]
  apply BitVec.eq_of_getLsbD_eq
  intro i
  simp only [execute, representative, BitVec.getLsbD_or, BitVec.getLsbD_and,
    BitVec.getLsbD_xor, BitVec.getLsbD_not, BitVec.getLsbD_allOnes, decide_eq_true i.isLt]
  simp

theorem regression (p : Program) :
    (∃ entry, execute p entry ≠ entry) ↔ key p ≠ 0 := by
  constructor
  · rintro ⟨entry, h⟩ he
    rw [normal, he] at h
    apply h
    change (entry &&& 0#6) ||| ((entry &&& ~~~0#6) &&& ~~~0#6) = entry
    rw [BitVec.and_zero, BitVec.zero_or, BitVec.not_zero, BitVec.and_allOnes,
      BitVec.and_allOnes]
  · intro h
    refine ⟨63, ?_⟩
    intro eq
    apply h
    rw [← witness p, eq, BitVec.xor_self]
    rfl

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
def breaks (old new : Program) := decide (key new &&& ~~~(key old) ≠ 0)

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
abbrev CoreLeaf := SavedGpr.Program × ReturnEffect

def coreMask (p : CoreLeaf) : Nat :=
  let g := (SavedGpr.execute p.1 63 ^^^ 63).toNat
  g % 2 + 2 * (returnMask p.2 / 2) + 32 * (g / 2)

theorem coreBound (p : CoreLeaf) : coreMask p < 1024 := by
  have h := (SavedGpr.execute p.1 63 ^^^ 63).isLt
  change _ < 64 at h
  have := returnMask_bound p.2
  simp only [coreMask]
  omega

def coreSample (i : Fin 1024) : CoreLeaf :=
  (SavedGpr.representative (BitVec.ofNat 6 (i.val % 2 + 2 * (i.val / 32))),
    returnRepresentative ⟨i.val % 32, by omega⟩)

private theorem canonical (k : SavedGpr.Mask) : SavedGpr.key (SavedGpr.representative k) = k := by
  change k &&& ~~~(0 : BitVec 6) = k
  rw [show ~~~(0 : BitVec 6) = BitVec.allOnes 6 by decide, BitVec.and_allOnes]

theorem coreExact (i : Fin 1024) : coreMask (coreSample i) = i.val := by
  simp only [coreMask, coreSample, SavedGpr.witness, canonical,
    returnRepresentative_exact, BitVec.toNat_ofNat]
  change (_ % 64 % 2 + _ + 32 * (_ % 64 / 2)) = _
  omega

inductive ModeOp
  | pxor
  | emms
  deriving DecidableEq

def dirty (trace : List ModeOp) :=
  trace.foldl (fun _ instruction => decide (instruction = .pxor)) false

theorem last_write (trace : List ModeOp) (op : ModeOp) :
    dirty (trace ++ [op]) = decide (op = .pxor) := by
  simp [dirty, List.foldl_append]

abbrev Leaf := CoreLeaf × List ModeOp

def mask (p : Leaf) : Nat :=
  coreMask p.1 + if dirty p.2 then 1024 else 0

theorem bound (p : Leaf) : mask p < 2048 := by
  have := coreBound p.1
  unfold mask
  split <;> omega

def sample (i : Fin 2048) : Leaf :=
  (coreSample ⟨i.val % 1024, by omega⟩,
    if i.val < 1024 then [] else [.pxor])

theorem exactMask (i : Fin 2048) : mask (sample i) = i.val := by
  simp only [mask, sample, coreExact]
  split <;> simp [dirty] <;> omega

private abbrev Field := Nat × String

private def dictionary : List Field :=
  ["RBX", "RSP", "MXCSR control bits", "x87 control word", "direction flag (DF)",
   "RBP", "R12", "R13", "R14", "R15", "x87 mode after MMX"].enum

private def activeFields (k : Nat) := dictionary.filter fun x => k.testBit x.1

private def render (xs : List Field) := String.intercalate ", " (xs.map Prod.snd)

def labels (k : Nat) : String := render (activeFields k)

abbrev Bits := BitVec 11

def losses (a b : Bits) : Bits := b &&& ~~~a

private theorem disjoint (a b : Bits) : losses a b &&& a = 0 := by
  apply BitVec.eq_of_getLsbD_eq
  intro i
  simp only [losses, BitVec.getLsbD_and, BitVec.getLsbD_not, BitVec.getLsbD_zero]
  cases a.getLsbD i.val <;> simp

private theorem proper (a b : Bits) (ha : a ≠ 0) : ~~~(losses a b) ≠ 0 := by
  intro h
  have eq := congrArg (fun x : Bits => ~~~x) h
  change ~~~(~~~(losses a b)) = ~~~0#11 at eq
  rw [BitVec.not_not, BitVec.not_zero] at eq
  have empty := disjoint a b
  rw [eq, BitVec.and_comm, BitVec.and_allOnes] at empty
  exact ha empty

private theorem unchanged (a b : Bits) : losses a b = 0 ↔ b &&& a = b := by
  constructor
  · intro h
    apply BitVec.eq_of_getLsbD_eq
    intro i
    have bit := congrArg (fun x : Bits => x.getLsbD i.val) h
    simp only [losses, BitVec.getLsbD_and, BitVec.getLsbD_not, BitVec.getLsbD_zero,
      decide_eq_true i.isLt] at bit
    rw [BitVec.getLsbD_and]
    cases ha : a.getLsbD i.val <;> simp_all
  · intro h
    unfold losses
    rw [← h, BitVec.and_assoc]
    apply BitVec.eq_of_getLsbD_eq
    intro i
    simp [BitVec.getLsbD_and, BitVec.getLsbD_not, i.isLt]

private theorem losses_zero (b : Bits) : losses 0 b = b := by
  change b &&& ~~~0#11 = b
  rw [BitVec.not_zero, BitVec.and_allOnes]

private theorem losses_complement (b : Bits) : losses (~~~b) b = b := by
  simp [losses]

/-- A caller may repair known clobbers and depend on a disjoint set of
    preserved components. A single new loss suffices for such a caller. -/
theorem exists_caller (a b : Bits) :
    (∃ live : Bits, live &&& a = 0 ∧ live &&& b ≠ 0) ↔ losses a b ≠ 0 := by
  constructor
  · rintro ⟨live, old, new⟩ h
    apply new
    rw [← (unchanged a b).mp h, BitVec.and_comm b a, ← BitVec.and_assoc, old]
    exact BitVec.zero_and
  · intro h
    refine ⟨losses a b, disjoint a b, ?_⟩
    rw [BitVec.and_comm, losses, ← BitVec.and_assoc, BitVec.and_self]
    exact h

def finding (sym : String) (a b : Bits) : Bool × Option SavedGpr.Finding :=
  let k := losses a b
  let names := labels k.toNat
  if k = 0 then (false, none)
  else (true, some ("sysv_return_state_violated", sym,
    if a = 0 then "ABI state preserved" else s!"preserved: {names}",
    names, s!"SysV return state no longer preserved by {sym}: {names}"))

theorem verdict (sym : String) (a b : Bits) :
    (finding sym a b).1 = true ↔ ∃ live : Bits, live &&& a = 0 ∧ live &&& b ≠ 0 := by
  rw [exists_caller]
  by_cases h : losses a b = 0 <;> simp only [finding, h, if_pos, if_neg, ne_eq] <;> simp_all

/-- Collapse restored and unchanged bits. When the old mask was nonzero
    use the complement of the loss set as the old representative. -/
def normalize (a b : Bits) : Bits × Bits :=
  let k := losses a b
  if k = 0 then (0, 0)
  else if a = 0 then (0, k) else (~~~k, k)

theorem exact_pair (sym : String) (a b : Bits) :
    finding sym a b = finding sym (normalize a b).1 (normalize a b).2 := by
  by_cases hz : losses a b = 0
  · rw [normalize, if_pos hz]
    simp only [finding, hz, show losses 0 0 = 0 by decide, if_true]
  by_cases ha : a = 0
  · subst a
    rw [normalize, if_neg hz, if_pos rfl, losses_zero]
  rw [normalize, if_neg hz, if_neg ha]
  simp only [finding, losses_complement, if_neg ha, if_neg (proper a b ha)]

def bits (p : Leaf) := BitVec.ofNat 11 (mask p)

def report (sym : String) (old new : Leaf) : Bool × Option SavedGpr.Finding :=
  finding sym (bits old) (bits new)

def leaf (b : Bits) := sample ⟨b.toNat, b.isLt⟩

theorem bits_leaf (b : Bits) : bits (leaf b) = b := by
  simp [bits, leaf, exactMask]

theorem reduction (sym : String) (old new : Leaf) :
    let pair := normalize (bits old) (bits new)
    report sym old new = report sym (leaf pair.1) (leaf pair.2) := by
  simp only [report, bits_leaf]
  exact exact_pair ..

theorem regression_iff (a b : Bits) :
    returnRegression (some a.toNat) (some b.toNat) = true ↔ losses a b ≠ 0 := by
  simp only [returnRegression, bne_iff_ne, ← BitVec.toNat_and]
  have h : (b &&& a).toNat = b.toNat ↔ b &&& a = b :=
    ⟨BitVec.eq_of_toNat_eq, fun eq => congrArg BitVec.toNat eq⟩
  rw [ne_eq, h, ← unchanged]

/-- Index and old-state choice used by the two exported tables. -/
def row (partialOld : Bool) (i : Fin 2048) : Leaf × Leaf :=
  let k := BitVec.ofNat 11 i.val
  (if partialOld then leaf (~~~k) else sample 0, sample i)

theorem table_covers (sym : String) (old new : Leaf) :
    let k := losses (bits old) (bits new)
    let entry := row (decide (bits old ≠ 0 ∧ k ≠ 0)) ⟨k.toNat, k.isLt⟩
    report sym old new = report sym entry.1 entry.2 := by
  let a := bits old
  let b := bits new
  let k := losses a b
  have hk : bits (sample ⟨k.toNat, k.isLt⟩) = k := bits_leaf k
  have h0 : bits (sample 0) = 0 := bits_leaf 0
  change finding sym a b = _
  rw [exact_pair]
  change finding sym (normalize a b).1 (normalize a b).2 =
    report sym (row (decide (a ≠ 0 ∧ k ≠ 0)) ⟨k.toNat, k.isLt⟩).1
      (row (decide (a ≠ 0 ∧ k ≠ 0)) ⟨k.toNat, k.isLt⟩).2
  have rep : BitVec.ofNat 11 k.toNat = k := by simp
  simp only [report, row, normalize, rep, hk]
  by_cases hz : k = 0
  · simp only [show losses a b = 0 from hz, hz, ne_eq, not_true_eq_false,
      and_false, decide_false, Bool.false_eq_true, if_false, if_true, h0]
  by_cases ha : a = 0
  · rw [if_neg hz, if_pos ha]
    rw [decide_eq_false (show ¬(a ≠ 0 ∧ k ≠ 0) from fun h => h.1 ha)]
    simp only [Bool.false_eq_true, if_false, h0]
  · rw [if_neg hz, if_neg ha, decide_eq_true (And.intro ha hz)]
    simp only [if_true, bits_leaf]

theorem needBoth :
    let ok := sample 0
    let bad := sample 2047
    (report "" ok bad).1 ≠ (report "" ok ok).1 ∧
      (report "" ok bad).1 ≠ (report "" bad bad).1 := by decide

theorem minimum_masks (selected : List Leaf)
    (covers : ∀ p, mask p ∈ selected.map mask) :
    2048 ≤ selected.length := by
  have h := PackIndexing.required_length (List.range 2048) (selected.map mask)
    (List.nodup_range 2048) (by
      intro k hk
      have key := covers (sample ⟨k, List.mem_range.mp hk⟩)
      rw [exactMask] at key
      exact key)
  simpa using h

/-- The eleven printed names form a nonempty prefix-free code. A new name
    that is a prefix of another needs an explicit delimiter proof here. -/
private theorem prefix_free : ∀ x ∈ dictionary, x.2.data ≠ [] ∧
    ∀ y ∈ dictionary, x.2.data <+: y.2.data → x = y := by decide

private def framed : List Field → List Char
  | [] => []
  | x :: xs => x.2.data ++ (", ".data ++ framed xs)

private theorem framed_go (s : String) (xs : List Field) :
    (String.intercalate.go s ", " (xs.map Prod.snd)).data ++ ", ".data =
      s.data ++ (", ".data ++ framed xs) := by
  induction xs generalizing s with
  | nil => simp [String.intercalate.go, framed]
  | cons x xs ih =>
    rw [List.map_cons, String.intercalate.go, ih]
    simp only [String.data_append, List.append_assoc, framed]

private theorem framed_render {xs : List Field} (valid : xs ⊆ dictionary) :
    framed xs = if (render xs).data = [] then [] else (render xs).data ++ ", ".data := by
  cases xs with
  | nil => rfl
  | cons x xs =>
    have h : framed (x :: xs) = (render (x :: xs)).data ++ ", ".data :=
      (framed_go x.2 xs).symm
    have nonempty : (render (x :: xs)).data ≠ [] := by
      intro he
      rw [he, List.nil_append] at h
      have length := congrArg List.length h
      have ht : x.2.data.length ≠ 0 := by simpa using (prefix_free x (valid (List.mem_cons_self ..))).1
      simp only [framed, List.length_append] at length
      omega
    rw [if_neg nonempty, h]

private theorem framed_injective {xs ys : List Field} (hx : xs ⊆ dictionary)
    (hy : ys ⊆ dictionary) (eq : framed xs = framed ys) : xs = ys := by
  induction xs generalizing ys with
  | nil =>
    cases ys with
    | nil => rfl
    | cons y ys =>
      exact False.elim (List.append_ne_nil_of_left_ne_nil
        (prefix_free y (hy (List.mem_cons_self ..))).1 _ eq.symm)
  | cons x xs ih =>
    have xp := prefix_free x (hx (List.mem_cons_self ..))
    cases ys with
    | nil => exact False.elim (List.append_ne_nil_of_left_ne_nil xp.1 _ eq)
    | cons y ys =>
      have yp := prefix_free y (hy (List.mem_cons_self ..))
      have a : x.2.data <+: framed (y :: ys) := by rw [← eq]; exact List.prefix_append ..
      have b : y.2.data <+: framed (y :: ys) := List.prefix_append ..
      have e : x = y := (List.prefix_or_prefix_of_prefix a b).elim
        (xp.2 y (hy (List.mem_cons_self ..))) (fun h => (yp.2 x (hx (List.mem_cons_self ..)) h).symm)
      subst y
      have tail := List.append_cancel_left (List.append_cancel_left (show
        x.2.data ++ (", ".data ++ framed xs) = x.2.data ++ (", ".data ++ framed ys) from eq))
      exact congrArg (x :: ·) (ih (fun _ h => hx (List.mem_cons_of_mem _ h))
        (fun _ h => hy (List.mem_cons_of_mem _ h)) tail)

theorem labels_injective {a b : Bits} (h : labels a.toNat = labels b.toNat) : a = b := by
  have valid (k : Nat) : activeFields k ⊆ dictionary := fun _ m => (List.mem_filter.mp m).1
  have eq : activeFields a.toNat = activeFields b.toNat := by
    apply framed_injective (valid _) (valid _)
    rw [framed_render (valid _), framed_render (valid _)]
    unfold labels at h
    rw [h]
  apply BitVec.eq_of_getLsbD_eq
  intro i
  have mem : i.val ∈ dictionary.map Prod.fst := by
    rw [show dictionary.map Prod.fst = List.range 11 by decide]
    exact List.mem_range.mpr i.isLt
  obtain ⟨x, hx, hi⟩ := List.mem_map.mp mem
  have test (k : Bits) : x ∈ activeFields k.toNat ↔ k.getLsbD i.val = true := by
    simp [activeFields, List.mem_filter, hx, hi, BitVec.getLsbD]
  exact Bool.eq_iff_iff.mpr (by rw [← test, ← test, eq])

theorem independent (a : Bits) (i : Fin 11) :
    ∃ p : Leaf, ∀ j : Fin 11, (bits p).getLsbD j.val =
      if i = j then !(a.getLsbD j.val) else a.getLsbD j.val := by
  refine ⟨leaf (a ^^^ BitVec.ofNat 11 (2 ^ i.val)), ?_⟩
  intro j
  rw [bits_leaf, BitVec.getLsbD_xor, BitVec.getLsbD_ofNat, Nat.testBit_two_pow]
  by_cases h : i = j <;> simp [h, j.isLt, ← Fin.ext_iff]

/- The loss set is printed verbatim. A second old-operand form is possible
   for every nonempty proper subset. Empty and full have no second form. -/
private def classIndex (a b : Bits) : Nat :=
  let k := losses a b
  if a = 0 ∨ k = 0 then k.toNat else k.toNat + 2047

private def before (r : Bool × Option SavedGpr.Finding) : String :=
  match r.2 with
  | some (_, _, old, _, _) => old
  | none => ""

private def after (r : Bool × Option SavedGpr.Finding) : String :=
  match r.2 with
  | some (_, _, _, new, _) => new
  | none => ""

private theorem after_eq (sym : String) (a b : Bits) :
    after (finding sym a b) = labels (losses a b).toNat := by
  unfold finding
  by_cases h : losses a b = 0
  · rw [if_pos h, h]
    rfl
  · rw [if_neg h]
    rfl

private theorem before_eq (sym : String) (a b : Bits) :
    (before (finding sym a b)).data.head? = some 'p' ↔ ¬(a = 0 ∨ losses a b = 0) := by
  by_cases h : losses a b = 0
  · rw [finding, if_pos h, h]
    simp [before]
  by_cases ha : a = 0
  · rw [finding, if_neg h, if_pos ha]
    simp only [ha, true_or, not_true_eq_false, iff_false]
    change some 'A' ≠ some 'p'
    decide
  · rw [finding, if_neg h, if_neg ha]
    simp only [ha, h, false_or, not_false_eq_true, iff_true]
    rfl

private theorem index_unique (sym : String) {a b c d : Bits}
    (h : finding sym a b = finding sym c d) :
    classIndex a b = classIndex c d := by
  have same := congrArg after h
  rw [after_eq, after_eq] at same
  have sameOld : (a = 0 ∨ losses a b = 0) ↔ (c = 0 ∨ losses c d = 0) := by
    have h' : ¬(a = 0 ∨ losses a b = 0) ↔ ¬(c = 0 ∨ losses c d = 0) := by
      rw [← before_eq sym, ← before_eq sym, h]
    simpa only [Decidable.not_not] using not_congr h'
  simp only [classIndex]
  simp only [sameOld]
  rw [labels_injective same]

private theorem index_bound (a b : Bits) : classIndex a b < 4094 := by
  have hs : (losses a b).toNat < 2048 := (losses a b).isLt
  simp only [classIndex]
  split
  · omega
  · rename_i h
    have hn : (~~~(losses a b)).toNat ≠ 0 := by
      exact fun eq => proper a b (fun ha => h (.inl ha)) (BitVec.eq_of_toNat_eq eq)
    rw [BitVec.toNat_not] at hn
    omega

private def representative (i : Nat) : Bits × Bits :=
  if i < 2048 then (0, BitVec.ofNat 11 i)
  else
    let k := BitVec.ofNat 11 (i - 2047)
    (~~~k, k)

private theorem classIndex_representative (i : Nat) (h : i < 4094) :
    classIndex (representative i).1 (representative i).2 = i := by
  unfold representative
  split
  · rename_i lt
    simp only [classIndex, losses_zero, true_or, if_true, BitVec.toNat_ofNat]
    exact Nat.mod_eq_of_lt lt
  · rename_i ge
    let k := BitVec.ofNat 11 (i - 2047)
    have eq : k.toNat = i - 2047 := by
      rw [show k = _ from rfl, BitVec.toNat_ofNat]
      exact Nat.mod_eq_of_lt (by omega)
    have nz : k ≠ 0 := by
      intro hk
      rw [hk] at eq
      change 0 = _ at eq
      omega
    have nz' : ~~~k ≠ 0 := by
      intro hk
      have he : (~~~k).toNat = 0 := by rw [hk]; rfl
      rw [BitVec.toNat_not, eq] at he
      omega
    change classIndex (~~~k) k = i
    simp only [classIndex, losses_complement, nz, nz', false_or, if_false, eq]
    omega

private theorem representative_classIndex (a b : Bits) :
    representative (classIndex a b) = normalize a b := by
  let k := losses a b
  have h : k.toNat < 2048 := k.isLt
  by_cases hz : k = 0
  · simp only [normalize, classIndex, show losses a b = 0 from hz, or_true, if_true]
    rfl
  by_cases ha : a = 0
  · rw [normalize, if_neg hz, if_pos ha, classIndex, if_pos (.inl ha),
      representative, if_pos h]
    simp
  · have pos : k.toNat ≠ 0 := fun he => hz (BitVec.eq_of_toNat_eq he)
    rw [normalize, if_neg hz, if_neg ha, classIndex, if_neg (not_or_intro ha hz),
      representative, if_neg (show ¬ k.toNat + 2047 < 2048 by omega)]
    simp

/-- Every valid index is realized by a pair of generated leaves. -/
def representativePair (i : Fin 4094) : Leaf × Leaf :=
  let p := representative i.val
  (leaf p.1, leaf p.2)

/-- These exact diagnostics include the substituted symbol, old and new
    operands and description. Only the symbol is held fixed across a suite. -/
theorem covers_reports (sym : String) (old new : Leaf) :
    ∃ i : Fin 4094, report sym old new =
      report sym (representativePair i).1 (representativePair i).2 := by
  refine ⟨⟨classIndex (bits old) (bits new), index_bound ..⟩, ?_⟩
  simp only [representativePair, representative_classIndex]
  exact reduction ..

theorem distinct_reports (sym : String) {i j : Fin 4094}
    (eq : report sym (representativePair i).1 (representativePair i).2 =
      report sym (representativePair j).1 (representativePair j).2) : i = j := by
  simp only [report, representativePair, bits_leaf] at eq
  have h := index_unique sym eq
  rw [classIndex_representative i i.isLt, classIndex_representative j j.isLt] at h
  exact Fin.ext h

theorem minimum_reports (sym : String) (suite : List (Leaf × Leaf))
    (covers : ∀ old new, ∃ p ∈ suite, report sym old new = report sym p.1 p.2) :
    4094 ≤ suite.length := by
  let getIndex (p : Leaf × Leaf) := classIndex (bits p.1) (bits p.2)
  have cover : List.range 4094 ⊆ suite.map getIndex := by
    intro i h
    let key := representative i
    obtain ⟨p, mem, exactReport⟩ := covers (leaf key.1) (leaf key.2)
    simp only [report, bits_leaf] at exactReport
    exact List.mem_map.mpr ⟨p, mem, (index_unique sym exactReport).symm.trans
      (classIndex_representative i (List.mem_range.mp h))⟩
  simpa using PackIndexing.required_length _ _ (List.nodup_range 4094) cover

/-- Even for a yes/no answer, two independently produced summaries must
    each distinguish every preservation mask. The observer is arbitrary,
    and may use different representations on the two sides. -/
theorem evidence_injective {α β : Type} (old : Bits → α) (new : Bits → β)
    (judge : α → β → Bool)
    (exactVerdict : ∀ a b, judge (old a) (new b) = true ↔ losses a b ≠ 0) :
    (∀ a b, old a = old b → a = b) ∧ (∀ a b, new a = new b → a = b) := by
  have self (a : Bits) : judge (old a) (new a) ≠ true := by
    simp [exactVerdict]
    exact (unchanged a a).mpr BitVec.and_self
  have separate (a b : Bits)
      (ab : judge (old a) (new b) ≠ true)
      (ba : judge (old b) (new a) ≠ true) : a = b := by
    simp [exactVerdict] at ab ba
    have ab := (unchanged a b).mp ab
    have ba := (unchanged b a).mp ba
    exact ba.symm.trans ((BitVec.and_comm ..).trans ab)
  constructor
  · intro a b eq
    exact separate a b (by rw [eq]; exact self b) (by rw [← eq]; exact self a)
  · intro a b eq
    exact separate a b (by rw [← eq]; exact self a) (by rw [eq]; exact self b)

/-- State needed when a subset of the return components will be combined
    with an independently varied complement. Local silence alone cannot
    distinguish preservation from a repaired or persistent old loss. -/
def slice (m a b : Bits) := (losses a b &&& m, decide (a &&& m = 0))

def plug (m a x : Bits) := (a &&& m) ||| (x &&& ~~~m)

private theorem plug_losses (m a b x y : Bits) :
    losses (plug m a x) (plug m b y) = plug m (losses a b) (losses x y) := by
  apply BitVec.eq_of_getLsbD_eq
  intro i
  cases h : m.getLsbD i.val <;> simp [losses, plug, h, i.isLt]

private theorem plug_project (m a x : Bits) :
    plug m a x &&& m = a &&& m ∧ plug m a x &&& ~~~m = x &&& ~~~m := by
  constructor <;> apply BitVec.eq_of_getLsbD_eq <;> intro i <;>
    cases h : m.getLsbD i.val <;> simp [plug, h, i.isLt]

private theorem plug_zero (m a x : Bits) :
    plug m a x = 0 ↔ a &&& m = 0 ∧ x &&& ~~~m = 0 := by
  constructor
  · intro h
    have projections := plug_project m a x
    simp [h] at projections
    exact ⟨projections.1.symm, projections.2.symm⟩
  · rintro ⟨ha,hx⟩
    rw [plug, ha, hx]
    decide

theorem replace_slice (sym : String) (m a b c d x y : Bits)
    (h : slice m a b = slice m c d) :
    finding sym (plug m a x) (plug m b y) = finding sym (plug m c x) (plug m d y) := by
  have hl : losses a b &&& m = losses c d &&& m := congrArg Prod.fst h
  have ho : a &&& m = 0 ↔ c &&& m = 0 := by
    simpa [slice] using congrArg Prod.snd h
  have eq : plug m (losses a b) (losses x y) = plug m (losses c d) (losses x y) := by
    simp only [plug, hl]
  simp only [finding, plug_losses, eq, plug_zero m a, plug_zero m c, ho]

/-- A single new loss anywhere outside the slice separates all distinct
    summaries. This gives a contextual lower bound for every proper slice. -/
theorem distinguishing_context (sym : String) (m a b c d spare : Bits)
    (outside : spare &&& ~~~m ≠ 0)
    (h : finding sym (plug m a 0) (plug m b spare) =
         finding sym (plug m c 0) (plug m d spare)) :
    slice m a b = slice m c d := by
  have extract (u v : Bits) :
      losses (plug m u 0) (plug m v spare) &&& m = losses u v &&& m := by
    rw [plug_losses]
    exact (plug_project ..).1
  have nonempty (u v : Bits) : losses (plug m u 0) (plug m v spare) ≠ 0 := by
    rw [plug_losses, losses_zero]
    exact fun h => outside ((plug_zero ..).mp h).2
  have eq := congrArg after h
  rw [after_eq, after_eq] at eq
  have old := before_eq sym (plug m a 0) (plug m b spare)
  rw [h, before_eq, eq_false (nonempty c d), eq_false (nonempty a b)] at old
  apply Prod.ext
  · exact (extract a b).symm.trans ((congrArg (fun z : Bits => z &&& m)
      (labels_injective eq)).trans (extract c d))
  · simp only [or_false, plug_zero, BitVec.zero_and, and_true] at old
    simpa [slice] using not_congr old.symm

end AbiLean.SysvBoundary.JointReturn
