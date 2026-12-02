import AbiLean.ModuleExports

namespace AbiLean.ModuleReexports

abbrev Row := ModuleExports.Row
abbrev ImportSurface := ModuleExports.ImportSurface

/-- The two compiler-probed names of a facade with independent direct imports. -/
def observe (row : Row) : ImportSurface × ImportSurface := ModuleExports.observe row

def canonical : List Row := ModuleExports.canonical

theorem reference_size : (BuiltinFloatingLiteral.reference 4).length = 256 :=
  ModuleExports.reference_size

theorem canonical_size : canonical.length = 16 := ModuleExports.canonical_size

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe :=
  ModuleExports.canonical_covers row

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 16 ≤ schedule.length :=
  ModuleExports.minimum_rows schedule covered

/-- Directed edge edits are a function of the two per-name observations. -/
def edits (observation : ImportSurface × ImportSurface) : (Bool × Bool) × (Bool × Bool) :=
  let ((a, b), (c, d)) := observation
  ((a && !c, b && !d), (!a && c, !b && d))

theorem same_observation_same_edits (a b : Row) (h : observe a = observe b) :
    edits (observe a) = edits (observe b) := congrArg edits h

end AbiLean.ModuleReexports
