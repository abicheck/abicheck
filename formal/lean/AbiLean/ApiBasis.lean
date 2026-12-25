import AbiLean.ApiBasis.Methods
import AbiLean.ApiBasis.Special
import AbiLean.ApiBasis.Constants
import AbiLean.ApiBasis.CTypes
import AbiLean.ApiBasis.Templates
import AbiLean.ApiBasis.Names
import AbiLean.ApiBasis.Layout
import AbiLean.ApiBasis.Language
import AbiLean.ApiBasis.Witnesses
import AbiLean.ApiBasis.Pairs.Facts

/-! Every computed row, in family order. -/
namespace AbiLean.ApiBasis

def rows : List Row :=
  Methods.rows ++
  Special.rows ++
  Constants.rows ++
  CTypes.rows ++
  Templates.rows ++
  Names.rows ++
  Layout.rows ++
  Language.rows

end AbiLean.ApiBasis
