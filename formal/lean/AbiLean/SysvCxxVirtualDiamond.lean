import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxVirtualDiamond

open AbiLean.HiddenContracts

inductive Swap
  | keep | ab | ag | bg
  deriving DecidableEq

inductive Method
  | alpha | beta | gamma
  deriving DecidableEq

abbrev Edit := Bool × Swap × Bool

def pairs : List (Swap × Bool) :=
  [(.keep, false), (.ab, false), (.ab, true), (.ag, false), (.ag, true),
   (.bg, false), (.bg, true)]

def edits : List Edit := [false, true].flatMap fun branch =>
  pairs.map fun (swap, reverse) => (branch, swap, reverse)

theorem complete (e : Edit) (valid : e.2.1 = .keep → e.2.2 = false) : e ∈ edits := by
  rcases e with ⟨b, s, d⟩
  cases b <;> cases s <;> cases d <;> first | decide | exact False.elim (by cases valid rfl)

theorem unique : edits.Nodup := by decide
theorem count : edits.length = 14 := by decide

def ascending : List Method := [.alpha, .beta, .gamma]

def image : Swap → Method → Method
  | .ab, .alpha => .beta
  | .ab, .beta => .alpha
  | .ag, .alpha => .gamma
  | .ag, .gamma => .alpha
  | .bg, .beta => .gamma
  | .bg, .gamma => .beta
  | _, m => m

def Method.value : Method → Nat
  | .alpha => 17
  | .beta => 29
  | .gamma => 43

def Method.label : Method → String
  | .alpha => "alpha"
  | .beta => "beta"
  | .gamma => "gamma"

def orderName (order : List Method) : String := String.intercalate "-" (order.map Method.label)

def label (e : Edit) : String :=
  let swapped := orderName (ascending.map (image e.2.1))
  let nominal := orderName ascending
  (if e.1 then "right-" else "left-") ++
    if e.2.2 then swapped ++ "-to-" ++ nominal else nominal ++ "-to-" ++ swapped

def broken (e : Edit) : Bool := e.2.1 != .keep

/-- Each edit is a transposition, so either direction induces the same
    dispatch permutation at fixed old-client slots. -/
def observe (probes : List Method) (e : Edit) : List Nat :=
  probes.map fun m => (image e.2.1 m).value

def schedule : List Method := [.alpha, .beta]

def native (audit : Bool) (e : Edit) : List Nat :=
  let calls := fun probes => (observe probes e).flatMap fun n => [n, 1]
  if audit then
    (if e.1 then [1, 16, 32] else [1, 32, 16]) ++ calls (ascending ++ ascending)
  else calls schedule

theorem detects : Exact (observe schedule) broken := by
  refine ⟨fun xs => xs != [17, 29], ?_⟩
  intro ⟨branch, swap, reverse⟩
  cases swap <;> rfl

theorem empty_insufficient : ¬ Exact (observe []) broken := by
  intro h
  cases h.same_label (false, .keep, false) (false, .ab, false) rfl

theorem singleton_insufficient (m : Method) : ¬ Exact (observe [m]) broken := by
  intro h
  cases m with
  | alpha => cases h.same_label (false, .keep, false) (false, .bg, false) rfl
  | beta => cases h.same_label (false, .keep, false) (false, .ag, false) rfl
  | gamma => cases h.same_label (false, .keep, false) (false, .ab, false) rfl

theorem minimum_probes (qs : List Method) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => exact False.elim (empty_insufficient exactness)
  | cons m rest =>
    cases rest with
    | nil => exact False.elim (singleton_insufficient m exactness)
    | cons n tail => simp [schedule]

def key (e : Edit) : Edit := (false, e.2)
def basis : List Edit := edits.filter fun e => decide (key e = e)

theorem basis_count : basis.length = 7 := by decide
theorem keys_unique : (basis.map key).Nodup := by decide

theorem key_mem (e : Edit) (valid : e.2.1 = .keep → e.2.2 = false) : key e ∈ basis :=
  List.mem_filter.mpr ⟨complete (key e) valid, by simp [key]⟩

theorem minimum_comparisons {Obs : Type} (scan : Edit → Obs) (selected : List Edit)
    (selected_valid : selected ⊆ edits)
    (separates : ∀ a ∈ edits, ∀ b ∈ edits, scan a = scan b → key a = key b)
    (covers : ∀ e ∈ edits, scan e ∈ selected.map scan) : 7 ≤ selected.length := by
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨e, he, heq⟩ := List.mem_map.mp member
    obtain ⟨r, hr, agrees⟩ := List.mem_map.mp (covers e (List.mem_filter.mp he).1)
    exact List.mem_map.mpr ⟨r, hr,
      (separates r (selected_valid hr) e (List.mem_filter.mp he).1 agrees).trans heq⟩
  simpa only [List.length_map, basis_count] using
    PackIndexing.required_length _ _ keys_unique subset

end AbiLean.SysvCxxVirtualDiamond
