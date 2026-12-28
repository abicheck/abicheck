import AbiLean.SysvVectorStack

/- Caller-provided storage for a 64-byte SysV MEMORY result. The address
   is carried in RDI and echoed in RAX. The object alignment is a caller
   precondition even though the hidden parameter has pointer representation. -/
namespace AbiLean.SysvAlignedResults

open SysvVectorStack (Width lanes widths)

def bytes (w : Width) : Nat := 8 * lanes w
def accepts (w : Width) (address : Nat) : Bool := address % bytes w == 0

theorem accepts_shift (w : Width) (address blocks : Nat) :
    accepts w (address + 64 * blocks) = accepts w address := by
  cases w <;> simp only [accepts, bytes, lanes] <;>
    congr 1 <;> omega

theorem phase_covers (w : Width) (address : Nat) :
    accepts w address = accepts w (address % 64) := by
  have split : address = address % 64 + 64 * (address / 64) := by omega
  conv => lhs; rw [split]
  exact accepts_shift _ _ _

/-- A replacement must accept every buffer the released caller could pass. -/
theorem compatible_iff (old new : Width) :
    (∀ p, accepts old p = true → accepts new p = true) ↔ bytes new ≤ bytes old := by
  cases old <;> cases new <;> simp only [accepts, bytes, lanes, beq_iff_eq] <;>
    constructor <;> intro h
  all_goals first
    | (intro p hp; omega)
    | (exact False.elim (by have impossible := h 16 (by decide); omega))
    | (exact False.elim (by have impossible := h 32 (by decide); omega))
    | decide

structure Fixture where
  old : Width
  new : Width
  phase : Nat
  deriving DecidableEq

def phases : List Nat := [0, 16, 32, 48]

def fixtures : List Fixture :=
  (widths.flatMap fun old =>
    widths.flatMap fun new => phases.map (fun phase => ⟨old, new, phase⟩)).filter
    (fun f => accepts f.old f.phase)

def key (f : Fixture) : Width × Width × Bool := (f.old, f.new, accepts f.new f.phase)

def basis : List Fixture :=
  fixtures.filter fun f =>
    f.phase == 0 || (f.phase == bytes f.old && !accepts f.new f.phase)

theorem fixtures_count : fixtures.length = 21 := by decide
theorem basis_count : basis.length = 12 := by decide

theorem basis_covers (f : Fixture) (member : f ∈ fixtures) : key f ∈ basis.map key := by
  have checked : fixtures.all (fun r => decide (key r ∈ basis.map key)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked f member)

theorem basis_for_address (old new : Width) (p : Nat) (allowed : accepts old p = true) :
    (old, new, accepts new p) ∈ basis.map key := by
  have small := Nat.mod_lt p (show 0 < 64 by decide)
  have phaseAllowed : accepts old (p % 64) = true := (phase_covers old p).symm.trans allowed
  have phase : p % 64 ∈ phases := by
    cases old <;> simp [phases, accepts, bytes, lanes] at phaseAllowed ⊢ <;> omega
  have width_mem (w : Width) : w ∈ widths := by cases w <;> decide
  have member : ⟨old, new, p % 64⟩ ∈ fixtures :=
    List.mem_filter.mpr ⟨List.mem_flatMap.mpr ⟨old, width_mem old,
      List.mem_flatMap.mpr ⟨new, width_mem new, List.mem_map.mpr ⟨p % 64, phase, rfl⟩⟩⟩,
      phaseAllowed⟩
  simpa only [key, ← phase_covers new p] using basis_covers ⟨old, new, p % 64⟩ member

theorem basis_minimum (schedule : List Fixture)
    (covers : ∀ f ∈ fixtures, key f ∈ schedule.map key) : 12 ≤ schedule.length := by
  have unique : (basis.map key).Nodup := by decide
  have subset : basis.map key ⊆ schedule.map key := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, basis_count] using PackIndexing.required_length _ _ unique subset

def row (f : Fixture) : String :=
  ",".intercalate [toString (bytes f.old), toString (bytes f.new),
    toString f.phase, if accepts f.new f.phase then "accept" else "reject"]

end AbiLean.SysvAlignedResults
