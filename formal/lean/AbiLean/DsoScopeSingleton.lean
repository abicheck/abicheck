/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScope

namespace AbiLean.DsoScope
open DsoLoad (Bytes)
open DsoProjection (Outcome request offer resolve)

/-- The only possible winner in a singleton search is the supplied file. -/
def annotate (lib : Bytes) : Outcome → Reply
  | .absent => .absent
  | .version => .version
  | .symbol => .symbol
  | .returned slot obs => .returned lib slot obs

/-- With one entry and no earlier objects, ordered resolution preserves
all outcomes of the original checker, including unsupported inputs. -/
theorem inspect_singleton (app filename lib : Bytes) :
    inspect app ⟨[(filename, lib)], []⟩ =
      (DsoProjection.inspect app filename lib).map (annotate lib) := by
  unfold inspect link DsoProjection.inspect
  cases request app with
  | none => rfl
  | some req =>
    obtain ⟨c,n⟩ := req
    by_cases hit : filename = n.library
    · subst filename
      simp [globals, load, pick, fileMatch, decode]
      cases offer lib with
      | none => rfl
      | some obj =>
        obtain ⟨d,e⟩ := obj
        by_cases soname : e.library = n.library
        · by_cases version : e.version = n.version
          · by_cases name : e.name = n.name <;>
              simp [guard, soname, version, name, eq_comm (a := n.name) (b := e.name),
                bindSymbol, pick, exports,
                resolve, finish, annotate, Function.comp_def]
          · simp [guard, soname, version, Ne.symm version, resolve, finish, annotate]
        · simp [guard, Alternative.failure, soname, Ne.symm soname, resolve]
    · simp [globals, load, pick, fileMatch, hit, Ne.symm hit, finish, annotate]

end AbiLean.DsoScope
