/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PackIndexing

/- Itanium §5.2.6, gABI GRP_COMDAT. One provider, no interposition.
Each TU instantiates index zero and optionally index one. All copies
of a specialization have identical definitions and default visibility.
The linker retains one definition per emitted key. -/
namespace AbiLean.SysvComdat

def exported : List Bool → Bool
  | [] => false
  | b :: rest => b || exported rest

theorem emission (xs : List Bool) : exported xs = true ↔ true ∈ xs := by
  induction xs with
  | nil => decide
  | cons x xs ih => cases x <;> simp [exported,ih]

/-- A legal old client can always import zero. It can import one only
when the old provider exports it. No weak undefined references. -/
def canBreak (a b : Bool) : Bool := a && !b

theorem witness (a b : Bool) :
    canBreak a b = true ↔ ∃ i : Bool, (i = false ∨ a = true) ∧ ¬(i = false ∨ b = true) := by
  cases a <;> cases b <;> decide

def symbol := "_ZN5VPoolIaLi1EE4takeEa"

def report (a b : Bool) : List String :=
  if canBreak a b then
    ["BREAKING", "4", "func_removed_elf_only", symbol,
     s!"Removed exported symbol (public declaration not verified from headers): {symbol}", symbol, "-",
     "instantiation_missing_from_binary", symbol,
     s!"Template instantiation '{symbol}' disappeared from the dynamic exports. Other instantiations of 'VPool::take' remain. An old strong reference fails at resolution if no other definition is in scope.",
     symbol, "-", "soname_bump_recommended", "DT_SONAME",
     "1 binary-incompatible change(s) detected but SONAME remains 'libv.so'. Consumers linked against 'libv.so' will encounter runtime failures. Recommended: bump SONAME to signal the ABI break.",
     "libv.so", "libv.so", "public_surface_shrank", "<surface>",
     "public surface shrank: 2 → 1 declarations (-1)", "2", "1"]
  else if a = b then ["UNCONFIRMED", "1"]
  else ["UNCONFIRMED", "1", "func_added", symbol, s!"New public function: {symbol}",
        "-", symbol, "public_surface_grew", "<surface>",
        "public surface grew: 1 → 2 declarations (+1)", "1", "2"]

def basis : List (Nat × Nat) := [(0,0), (0,1), (1,0)]

def mask (n : Nat) := [n % 2 == 1, n / 2 == 1]

def canonical (a b : Bool) : Nat × Nat :=
  if a = b then (0,0) else if a then (1,0) else (0,1)

def view (p : Nat × Nat) :=
  let a := exported (mask p.1)
  let b := exported (mask p.2)
  (canBreak a b, report a b)

theorem preserves (xs ys : List Bool) :
    let a := exported xs
    let b := exported ys
    canonical a b ∈ basis ∧ view (canonical a b) = (canBreak a b, report a b) := by
  dsimp only
  cases exported xs <;> cases exported ys <;> exact ⟨by decide, rfl⟩

theorem minimum (ps : List (Nat × Nat))
    (h : ∀ p ∈ basis, view p ∈ ps.map view) : 3 ≤ ps.length := by
  have sub : basis.map view ⊆ ps.map view := by
    intro v hv
    obtain ⟨p,hp,rfl⟩ := List.mem_map.mp hv
    exact h p hp
  have bound := PackIndexing.required_length _ _ (by decide : (basis.map view).Nodup) sub
  simpa [basis] using bound

theorem need_both : report true false ≠ report false false ∧
    report true false ≠ report true true := by decide

def exportRows : IO Unit := do
  for i in List.range 4 do
    for j in List.range 4 do
      let p := canonical (exported (mask i)) (exported (mask j))
      IO.println (String.intercalate "\t" ([toString i, toString j, toString p.1,
        toString p.2, toString (view (i,j)).1] ++ (view (i,j)).2))

end AbiLean.SysvComdat
