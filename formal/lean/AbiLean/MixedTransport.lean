import AbiLean.PackIndexing

/- SysV AMD64, named scalar prefix arguments followed by
   { unsigned char tag; double value; }, a long and a double.
   The natural record occupies INTEGER and SSE eightbytes. Packing to
   one byte misaligns the double and forces MEMORY. The projection
   distinguishes registers from stack, not absolute register numbers. -/
namespace AbiLean.MixedTransport

abbrev Pressure := Nat × Nat

structure Route where
  pairRegs : Bool
  intReg : Bool
  fpReg : Bool
  deriving DecidableEq

/-- Either reserve both registers or return the entire tentative allocation. -/
def reserve (p : Pressure) (unaligned : Bool) : Pressure :=
  if !unaligned && p.1 < 6 && p.2 < 8 then (p.1 + 1, p.2 + 1) else p

theorem rollback (p : Pressure) (unaligned : Bool)
    (blocked : unaligned = true ∨ 6 ≤ p.1 ∨ 8 ≤ p.2) :
    reserve p unaligned = p := by
  simp only [reserve, Bool.and_eq_true, Bool.not_eq_true', decide_eq_true_eq]
  split
  · rcases blocked with h | h | h
    · simp_all
    · omega
    · omega
  · rfl

def route (p : Pressure) (unaligned : Bool) : Route :=
  let next := reserve p unaligned
  ⟨decide (next ≠ p), decide (next.1 < 6), decide (next.2 < 8)⟩

/-- Observe both sides, including the two sentinels following the record. -/
def key (p : Pressure) := (route p false, route p true)

/-- One free register differs from two: only the latter leaves space for
    the sentinel on the natural side. With either bank full the record
    always goes to memory, so only the other bank's availability matters. -/
def representative (p : Pressure) : Pressure :=
  if 6 ≤ p.1 then (6, if 8 ≤ p.2 then 8 else 0)
  else if 8 ≤ p.2 then (0, 8)
  else (if p.1 = 5 then 5 else 0, if p.2 = 7 then 7 else 0)

def selected : List Pressure := [(0,0), (5,0), (0,7), (5,7), (6,0), (0,8), (6,8)]

def full : List Pressure := (List.range 7).flatMap fun i =>
  (List.range 9).map fun j => (i,j)

theorem size : full.length = 63 ∧ selected.length = 7 := by decide +kernel

theorem represents (p : Pressure) : representative p ∈ selected := by
  unfold representative
  repeat' first | split | decide

theorem preserves (p : Pressure) (hp : p ∈ full) : key (representative p) = key p := by
  have checked : full.all (fun q => decide (key (representative q) = key q)) = true := by
    decide +kernel
  exact of_decide_eq_true (List.all_eq_true.mp checked p hp)

theorem covers (p : Pressure) (hp : p ∈ full) : key p ∈ selected.map key :=
  List.mem_map.mpr ⟨_, represents p, preserves p hp⟩

theorem selected_in_full : selected ⊆ full := by decide +kernel

theorem minimum (schedule : List Pressure)
    (all : ∀ p ∈ full, key p ∈ schedule.map key) : 7 ≤ schedule.length := by
  have distinct : (selected.map key).Nodup := by decide +kernel
  have included : selected.map key ⊆ schedule.map key := by
    intro k hk
    obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hk
    exact all p (selected_in_full hp)
  simpa [size.2] using PackIndexing.required_length _ _ distinct included

theorem transfer {α : Type} (observe : Pressure → α)
    (factors : ∀ p ∈ full, ∀ q ∈ full, key p = key q → observe p = observe q)
    (p : Pressure) (hp : p ∈ full) :
    observe (representative p) = observe p :=
  factors _ (selected_in_full (represents p)) p hp (preserves p hp)

end AbiLean.MixedTransport
