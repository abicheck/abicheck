import AbiLean.ApiBasis.Layout.Enum

/-!
# The `enum`, `enum_fixed_underlying` and `enum_class` rows

The three constructs share one list of edits, as the fixtures of
`abiforge/model/api_basis/layout_enums.py` do: only the declaration around
the enumerators differs.
-/
namespace AbiLean.ApiBasis.Enum

structure Construct where
  construct : String
  /-- How the edit names of this construct begin. -/
  word : String
  shell : List Enumerator → Decl

def plain : Construct := ⟨"enum", "plain_enum", fun es => { enumerators := es }⟩
def fixed : Construct :=
  ⟨"enum_fixed_underlying", "fixed_enum",
    fun es => { enumerators := es, underlying := some (4, true) }⟩
def scopedEnum : Construct :=
  ⟨"enum_class", "scoped_enum", fun es => { enumerators := es, isScoped := true }⟩

def e (name : String) (init : Init := .next) (means : String := name) : Enumerator :=
  { name, init, means }

def tones : List Enumerator := [e "DARK", e "LIGHT"]
def modes : List Enumerator := [e "OFF", e "SLOW", e "FAST"]

namespace Construct
variable (k : Construct)

/-- The client passes each enumerator and stores one the library writes. -/
def client : List Use :=
  .hold :: modes.map fun x => .pass x.means x.name (k.shell []).isScoped

def edit (cls name : String) (new : Decl) : Edit iface :=
  { cls := k.construct ++ "/" ++ cls, edit := name, old := k.shell modes, new, uses := k.client }

def dispatched (cls : String) (new : List Enumerator) : Edit iface :=
  k.edit cls ("dispatched_" ++ k.word ++ "_" ++ cls) (k.shell new)

def edits : List (Edit iface) := [
  k.dispatched "enumerator_appended" (modes ++ [e "MAX"]),
  k.dispatched "enumerator_inserted" [e "OFF", e "IDLE", e "SLOW", e "FAST"],
  k.dispatched "enumerator_removed" [e "OFF", e "SLOW"],
  k.dispatched "enumerator_value_changed" [e "OFF", e "SLOW" (.val 10), e "FAST"],
  k.dispatched "enumerator_values_swapped" [e "OFF", e "SLOW" (.val 2), e "FAST" (.val 1)],
  k.dispatched "enumerator_renamed" [e "OFF", e "SLOW", e "QUICK" .next "FAST"],
  k.dispatched "enumerator_alias_added" (modes ++ [e "TURBO" (.same "FAST")]),
  -- Nothing in the library takes the enum: the client uses its number.
  { cls := k.construct ++ "/enum_removed", edit := "used_" ++ k.word ++ "_removed",
    old := k.shell [e "LIMIT" (.val 8)],
    new := { k.shell [e "LIMIT" (.val 8)] with declared := false },
    uses := [.value "LIMIT" (k.shell []).isScoped] }]

/-- No old client names the new enum: it goes on using an enum beside it. -/
def added (name : String) : Edit iface.named :=
  { cls := k.construct ++ "/enum_added", edit := name
    old := [("Tone", k.shell tones)]
    new := [("Tone", k.shell tones), ("Added", k.shell modes)]
    uses := [("Tone", .hold)] ++ tones.map fun x =>
      ("Tone", .pass x.means x.name (k.shell []).isScoped) }

end Construct

def edits : List (Edit iface) :=
  plain.edits ++ fixed.edits ++ scopedEnum.edits ++ [
  plain.edit "range_exceeds_underlying" "dispatched_plain_enum_outgrew_int"
    (plain.shell (modes ++ [e "ALL" (.val 0x100000000)])),
  plain.edit "underlying_type_change" "dispatched_plain_enum_packed"
    { plain.shell modes with short := true },
  fixed.edit "underlying_type_change" "dispatched_fixed_enum_narrowed"
    { fixed.shell modes with underlying := some (1, true) },
  scopedEnum.edit "underlying_type_change" "dispatched_scoped_enum_narrowed"
    { scopedEnum.shell modes with underlying := some (1, true) },
  plain.edit "scoped_change" "dispatched_plain_enum_became_scoped"
    { plain.shell modes with isScoped := true },
  fixed.edit "scoped_change" "dispatched_fixed_enum_became_scoped"
    { fixed.shell modes with isScoped := true },
  scopedEnum.edit "scoped_change" "dispatched_scoped_enum_became_plain"
    { fixed.shell modes with isScoped := false },
  fixed.edit "became_opaque" "dispatched_fixed_enum_became_opaque"
    { fixed.shell modes with defined := false },
  scopedEnum.edit "became_opaque" "dispatched_scoped_enum_became_opaque"
    { scopedEnum.shell modes with defined := false }]

def beside : List (Edit iface.named) := [
  plain.added "enum_added", fixed.added "fixed_enum_added", scopedEnum.added "enum_class_added"]

end AbiLean.ApiBasis.Enum
