import AbiLean.ApiBasis.Layout.RecordRows
import AbiLean.ApiBasis.Layout.EnumRows
import AbiLean.ApiBasis.Layout.ClassRows
import AbiLean.ApiBasis.Layout.FunctionRows

/-!
# Family `layout`

Records, inheritance, virtual functions, enums and free functions. Each kind
of declaration is an `Interface`: what a client compiles in and what a library
answers. Every row is `Edit.row` of a pair of declarations.
-/
namespace AbiLean.ApiBasis.Layout

def rows : List Row :=
  Record.edits.map Edit.row ++ Class.edits.map Edit.row ++
    Enum.edits.map Edit.row ++ Export.edits.map Edit.row

/-- Every client of the family compiles against the old header and runs on
the old library, so a row's outcome is the edit's alone. -/
theorem old_side_valid :
    (Record.edits.all Edit.wellFormed && Class.edits.all Edit.wellFormed &&
      Enum.edits.all Edit.wellFormed && Export.edits.all Edit.wellFormed) = true := by
  decide +kernel

end AbiLean.ApiBasis.Layout
