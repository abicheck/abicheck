import AbiLean.SysvCxxVectorTargetReturn

namespace AbiLean.SysvCxxVector512

open AbiLean.HiddenContracts

inductive Mode
  | base | avx | avx512f
  deriving DecidableEq

inductive Target
  | xmm | ymm | zmm
  deriving DecidableEq

inductive Carrier
  | memory | avx (xmmOnly : Bool) | direct (target : Target)
  deriving DecidableEq

abbrev Endpoint := Mode × Target
abbrev Transition := Endpoint × Endpoint

def modes : List Mode := [.base, .avx, .avx512f]
def targets : List Target := [.xmm, .ymm, .zmm]
def endpoints : List Endpoint := modes.flatMap fun m => targets.map fun t => (m, t)

def transitions : List Transition :=
  endpoints.flatMap fun a => endpoints.map fun b => (a, b)

theorem endpoints_complete (p : Endpoint) : p ∈ endpoints := by
  rcases p with ⟨m, t⟩
  cases m <;> cases t <;> decide

theorem transitions_complete (p : Transition) : p ∈ transitions :=
  List.mem_flatMap.mpr ⟨p.1, endpoints_complete p.1,
    List.mem_map.mpr ⟨p.2, endpoints_complete p.2, rfl⟩⟩

theorem transitions_unique : transitions.Nodup := by decide
theorem transition_count : transitions.length = 81 := by decide

def Mode.label : Mode → String
  | .base => "base"
  | .avx => "avx"
  | .avx512f => "avx512f"

def Target.label : Target → String
  | .xmm => "xmm"
  | .ymm => "ymm"
  | .zmm => "zmm"

def caseName (p : Transition) : String :=
  p.1.1.label ++ "-" ++ p.1.2.label ++ "-to-" ++ p.2.1.label ++ "-" ++ p.2.2.label

/-- TU options decide whether the shape is direct in LLVM IR.
    Local features decide how a direct vector is legalized. -/
def carrier (m : Mode) (t : Target) : Carrier :=
  match m with
  | .base => .memory
  | .avx => .avx (decide (t = .xmm))
  | .avx512f => .direct t

def carriers (p : Transition) : Carrier × Carrier :=
  (carrier p.1.1 p.1.2, carrier p.2.1 p.2.2)

def prefixes : List Nat := List.range 9

theorem prefixes_complete (n : Nat) : n ∈ prefixes ↔ n < 9 := List.mem_range

theorem prefix_count : prefixes.length = 9 := by decide

/-- The front end uses one SSE slot for the direct vector. Legalization
    under narrower local features can spill some of its register pieces. -/
def Carrier.argument (c : Carrier) (n : Nat) : String :=
  if n ≥ 8 then "stack"
  else match c with
  | .memory | .avx _ => "stack"
  | .direct .xmm => if n ≥ 5 then s!"xmm{8 - n}+stack" else "xmm"
  | .direct .ymm => if n = 7 then "ymm1+stack" else "ymm"
  | .direct .zmm => "zmm"

/-- Seven doubles precede a mixed INTEGER/SSE record. The record takes
    the eighth SSE slot only when at least one GPR is still available. -/
def mixedSseSlots (integers : Nat) (hiddenResult : Bool) : Nat :=
  if integers + (if hiddenResult then 1 else 0) < 6 then 8 else 7

def pairPrefixes : List Nat := [0, 4, 6, 7, 8]

def Target.pieces : Target → Nat
  | .xmm => 4
  | .ymm => 2
  | .zmm => 1

/-- A direct second argument may consume the remaining machine registers
    or spill wholly. An IR byval argument keeps its own aligned stack slot. -/
def Carrier.pair (c : Carrier) (n : Nat) : String × String :=
  let first := c.argument n
  let second := match c with
    | .memory | .avx _ => "stack+64"
    | .direct t =>
      if n ≥ 8 then "stack+64"
      else if n = 7 then (if t = .zmm then "stack" else "stack+64")
      else
        let used := min (n + t.pieces) 8
        if used = 8 then "split-stack" else c.argument used
  (first, second)

theorem second_direct_vector_spills_after_four_doubles :
    Carrier.pair (.direct .xmm) 4 = ("xmm", "split-stack") ∧
    Carrier.pair (.direct .ymm) 4 = ("ymm", "ymm") := ⟨rfl, rfl⟩

theorem second_byval_slot_moves_after_first_spill :
    Carrier.pair (.direct .ymm) 7 = ("ymm1+stack", "stack+64") ∧
    Carrier.pair (.direct .zmm) 7 = ("zmm", "stack") := ⟨rfl, rfl⟩

theorem both_vectors_stack_after_eight_doubles (c : Carrier) :
    c.pair 8 = ("stack", "stack+64") := by cases c <;> rfl

def Carrier.tuWidth : Carrier → Nat
  | .memory => 16
  | .avx _ => 32
  | .direct _ => 64

def Carrier.localWidth : Carrier → Nat
  | .memory | .avx true | .direct .xmm => 16
  | .avx false | .direct .ymm => 32
  | .direct .zmm => 64

/-- The first two counts are the IR and machine vector slots in use.
    The final count is the unaligned end of the occupied stack area. -/
abbrev PairState := Nat × Nat × Nat

def mixedPlacement (c : Carrier) (width : Nat) (st : PairState) : String × PairState :=
  let (front, machine, stack) := st
  if width > c.tuWidth || front = 8 then
    let offset := ((stack + width - 1) / width) * width
    (if offset = 0 then "stack" else s!"stack+{offset}", (front, machine, offset + width))
  else
    let chunk := min width c.localWidth
    let pieces := width / chunk
    let resident := min pieces (8 - machine)
    let bank := if chunk = 16 then "xmm" else if chunk = 32 then "ymm" else "zmm"
    let label := if resident = 0 then
        if stack = 0 then "split-stack" else s!"split-stack+{stack}"
      else
        (if width = 32 then "small-" else "") ++ bank ++
          (if resident < pieces then s!"{resident}+stack" else "")
    (label, (front + 1, machine + resident, stack + (pieces - resident) * chunk))

def Carrier.mixedPair (c : Carrier) (n first second : Nat) : String × String :=
  let (a, next) := mixedPlacement c first (n, n, 0)
  let (b, _) := mixedPlacement c second next
  (a, b)

def mixedPairCases : List (Nat × Nat × Nat) :=
  [(0, 32, 64), (6, 32, 64), (7, 32, 64), (8, 32, 64),
   (0, 64, 32), (6, 64, 32), (7, 64, 32), (8, 64, 32)]

theorem mixed_second_only_changes_with_tu :
    Carrier.mixedPair (.avx false) 0 32 64 = ("small-ymm", "stack") ∧
    Carrier.mixedPair (.direct .ymm) 0 32 64 = ("small-ymm", "ymm") := ⟨rfl, rfl⟩

theorem mixed_second_stack_kinds_differ :
    Carrier.mixedPair (.avx true) 6 32 64 = ("small-xmm", "stack") ∧
    Carrier.mixedPair (.direct .xmm) 6 32 64 = ("small-xmm", "split-stack") := ⟨rfl, rfl⟩

def Carrier.labels (c : Carrier) : List String :=
  prefixes.map c.argument ++
  [c.argument (mixedSseSlots 5 false), c.argument (mixedSseSlots 6 false),
   c.argument (mixedSseSlots 4 true), c.argument (mixedSseSlots 5 true)] ++
  pairPrefixes.map (fun n => let (a, b) := c.pair n; a ++ "/" ++ b) ++
  mixedPairCases.map (fun (n, x, y) => let (a, b) := c.mixedPair n x y; a ++ "/" ++ b) ++
  [(match c with | .memory | .avx _ => "sret" | .direct t => t.label),
   (match c with | .memory | .avx _ => "stack" | .direct _ => "zmm"),
   (match c with | .memory | .avx _ => "sret" | .direct _ => "zmm")]

theorem mixed_five_keeps_vector_on_stack (c : Carrier) :
    c.argument (mixedSseSlots 5 false) = "stack" := rfl

theorem mixed_six_frees_last_sse_slot :
    targets.map (fun t => Carrier.argument (.direct t) (mixedSseSlots 6 false)) =
      ["xmm1+stack", "ymm1+stack", "zmm"] := rfl

theorem hidden_result_four_keeps_vector_on_stack (c : Carrier) :
    c.argument (mixedSseSlots 4 true) = "stack" := rfl

theorem hidden_result_five_frees_last_sse_slot :
    targets.map (fun t => Carrier.argument (.direct t) (mixedSseSlots 5 true)) =
      ["xmm1+stack", "ymm1+stack", "zmm"] := rfl

theorem xmm_partial_spills :
    [5, 6, 7].map (Carrier.argument (.direct .xmm)) =
      ["xmm3+stack", "xmm2+stack", "xmm1+stack"] := rfl

theorem ymm_last_slot_spills : Carrier.argument (.direct .ymm) 7 = "ymm1+stack" := rfl

theorem exhausted_bank_on_stack (c : Carrier) : c.argument 8 = "stack" := rfl

def changed (p : Transition) : Bool := (carriers p).1 != (carriers p).2

def native (p : Transition) : List Nat :=
  if changed p then [97, 73, 104, 109, 113, 99, 93]
  else [97, 73, 104, 109, 113, 99, 93, 37, 38, 40, 43, 47, 52, 58, 65, 110, 114, 77, 87, 98, 105, 63, 84, 91, 57, 78, 85, 31, 37, 31]

def joint (p : Transition) :
    (Carrier × Carrier) × (List String × List String) × Bool × List Nat :=
  (carriers p, ((carriers p).1.labels, (carriers p).2.labels), changed p, native p)

theorem translation_unit_alone_insufficient :
    ¬ Exact (fun p : Transition => (p.1.1, p.2.1)) changed := by
  intro h
  cases h.same_label ((.avx512f, .xmm), (.avx512f, .xmm))
    ((.avx512f, .xmm), (.avx512f, .zmm)) rfl

theorem local_targets_alone_insufficient :
    ¬ Exact (fun p : Transition => (p.1.2, p.2.2)) changed := by
  intro h
  cases h.same_label ((.base, .xmm), (.base, .xmm)) ((.base, .xmm), (.avx512f, .xmm)) rfl

theorem same_target_crosses_memory_boundary (t : Target) :
    changed ((.base, t), (.avx512f, t)) = true ∧
    changed ((.avx512f, t), (.avx, t)) = true := by cases t <;> decide

theorem carriers_sufficient : Exact carriers changed :=
  ⟨fun (a, b) => a != b, fun _ => rfl⟩

def endpointRepresentative (p : Endpoint) : Endpoint :=
  match p.1 with
  | .base => (.base, .xmm)
  | .avx => (.avx, if p.2 = .xmm then .xmm else .ymm)
  | .avx512f => p

def representative (p : Transition) : Transition :=
  (endpointRepresentative p.1, endpointRepresentative p.2)

def representatives : List Transition :=
  transitions.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 36 := by decide

theorem representative_complete (p : Transition) : representative p ∈ representatives := by
  apply List.mem_filter.mpr
  refine ⟨transitions_complete _, ?_⟩
  apply decide_eq_true
  rcases p with ⟨⟨m, a⟩, ⟨n, b⟩⟩
  cases m <;> cases n <;> cases a <;> cases b <;> rfl

def recoverEndpoint : Carrier → Endpoint
  | .direct t => (.avx512f, t)
  | .memory => (.base, .xmm)
  | .avx true => (.avx, .xmm)
  | .avx false => (.avx, .ymm)

def recover (p : Carrier × Carrier) : Transition := (recoverEndpoint p.1, recoverEndpoint p.2)

theorem recover_representative (p : Transition) : recover (carriers p) = representative p := by
  rcases p with ⟨⟨m, a⟩, ⟨n, b⟩⟩
  cases m <;> cases n <;> cases a <;> cases b <;> rfl

theorem representative_keeps_joint (p : Transition) : joint (representative p) = joint p := by
  rcases p with ⟨⟨m, a⟩, ⟨n, b⟩⟩
  cases m <;> cases n <;> cases a <;> cases b <;> rfl

theorem representative_exact (p q : Transition) :
    joint p = joint q ↔ representative p = representative q := by
  constructor
  · intro h
    simpa only [joint, recover_representative] using congrArg (fun j => recover j.1) h
  · intro h
    simpa only [representative_keeps_joint] using congrArg joint h

theorem minimum_joint (qs : List Transition)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) : representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxVector512
