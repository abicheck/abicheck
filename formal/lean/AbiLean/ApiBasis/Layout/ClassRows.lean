import AbiLean.ApiBasis.Layout.ClassRules

/-!
# The `inheritance` and `class_virtual` rows

One `Program` per fixture of `abiforge/model/api_basis/layout_classes.py`. A
row states declarations; offsets, vtables and slots are computed from them.
-/
namespace AbiLean.ApiBasis.Class
open AbiLean.Layout (FType)

def int32 (name : String) : FType := ⟨name, 4, 4⟩
def id (name : String) (params : List Ty := [.int]) : Id := { name, params }
def fn (name : String) (params : List Ty := [.int]) : Method := { id := id name params }
def vfn (name : String) (params : List Ty := [.int]) : Method :=
  { fn name params with isVirtual := true }
def ctor : Method := { id := id ctorName [] }
def dtor : Method := { id := id dtorName [] }
def vdtor : Method := { dtor with isVirtual := true }
def cls (name : String) (bases : List Base) (fields : List String) (methods : List Method := []) :
    Decl :=
  { name, bases, fields := fields.map int32, methods }
def pub (name : String) : Base := { name }
def virt (name : String) : Base := { name, isVirtual := true }

def edit (group : String) (name : String) (old new : Program) (uses : List Use) : Edit iface :=
  { cls := group, edit := name, old, new, uses }

/-! ## Bases -/

def derived (base : List Base) (baseFields : List String := ["kind"]) : Program :=
  [cls "Base" [] baseFields, cls "Extra" [] ["extra"], cls "Derived" base ["size"]]
def usesDerived : List Use :=
  [.make "Derived", .field "Derived" "size", .field "Derived" "kind", .upcast "Derived" "Base"]
def ofDerived (c name : String) (new : Program) : Edit iface :=
  edit ("inheritance/" ++ c) name (derived [pub "Base"]) new usesDerived

def branch (root : Base) : Program := [cls "Root" [] ["kind"], cls "Branch" [root] ["size"]]
def both (bases : List Base) : Program :=
  [cls "Left" [] ["left"], cls "Right" [] ["right"], cls "Both" bases ["own"]]

/-- `struct Category {}; struct Problem : Category {};` -/
def thrown (a : Access) : Program :=
  [cls "Category" [] [], cls "Problem" [{ name := "Category", access := a }] []]

/-- `Base` is a `long` and an `int`, so four padding bytes end it. -/
def padded (methods : List Method) : Program :=
  [{ name := "Base", fields := [⟨"a", 8, 8⟩, int32 "b"], methods },
   cls "Derived" [pub "Base"] ["c"]]

def inheritance : List (Edit iface) := [
  ofDerived "base_add_nonvirtual" "used_base_added" (derived [pub "Base", pub "Extra"]),
  ofDerived "base_remove" "used_base_removed" (derived []),
  ofDerived "base_add_virtual" "used_virtual_base_added" (derived [pub "Base", virt "Extra"]),
  ofDerived "base_became_virtual" "used_base_became_virtual" (derived [virt "Base"]),
  edit "inheritance/base_became_nonvirtual" "used_base_became_nonvirtual" (branch (virt "Root"))
    (branch (pub "Root")) [.make "Branch", .field "Branch" "size", .field "Branch" "kind"],
  edit "inheritance/base_reorder" "used_bases_reordered" (both [pub "Left", pub "Right"])
    (both [pub "Right", pub "Left"])
    [.make "Both", .field "Both" "left", .field "Both" "right", .field "Both" "own",
     .upcast "Both" "Right"],
  ofDerived "base_layout_changed" "used_base_grew" (derived [pub "Base"] ["kind", "more"]),
  ofDerived "base_access_changed" "used_base_became_private"
    (derived [{ name := "Base", access := .priv }]),
  edit "inheritance/base_access_changed" "exception_base_became_private" (thrown .pub)
    (thrown .priv) [.catchAs "Problem" "Category"],
  edit "inheritance/base_layout_changed" "used_base_declared_destructor" (padded [])
    (padded [dtor]) [.make "Derived", .field "Derived" "c", .field "Derived" "b"]]

/-! ## Virtual functions -/

def service (methods : List Method) : Program :=
  [{ cls "Service" [] ["seed"] (ctor :: methods) with constructed := true }]
def serviceMethods : List Method := [vdtor, vfn "open", fn "status", vfn "close"]
/-- The client overrides `open`, calls the base's version and hands its object
to the library, whose object it calls in turn. -/
def usesService : List Use :=
  [.derive "Service" [id "open"], .callOn "Service" (id "open"),
   .callVia "Service" (id "close"), .callVia "Service" (id "status")]
def ofService (c name : String) (new : List Method) : Edit iface :=
  edit ("class_virtual/" ++ c) name (service serviceMethods) (service new) usesService

def device (methods : List Method) : Program :=
  [{ cls "Device" [] [] methods with constructed := true }]
def ofDevice (c name : String) (new : List Method) (uses : List Use) : Edit iface :=
  edit ("class_virtual/" ++ c) name (device [vfn "read", vfn "write"]) (device new) uses
def callsDevice : List Use := [.callVia "Device" (id "read"), .callVia "Device" (id "write")]

/-- A class the client derives from by overriding *f*. -/
def hook (name : String) (methods : List Method) : Program := [cls name [] [] methods]
def ofHook (c name : String) (old new : List Method) (f : Id) : Edit iface :=
  edit ("class_virtual/" ++ c) name (hook "Hook" old) (hook "Hook" new) [.derive "Hook" [f]]

def plugin (d : Decl → Decl) : Program :=
  [d (cls "Plugin" [] [] [vfn "start", fn "stop"])]
def usesPlugin : List Use :=
  [.make "Plugin", .callVia "Plugin" (id "start"), .callOn "Plugin" (id "stop")]
def ofPlugin (c name : String) (d : Decl → Decl) : Edit iface :=
  edit ("class_virtual/" ++ c) name (plugin fun x => x) (plugin d) usesPlugin

def getter (isVirtual : Bool) : Program :=
  [cls "Value" [] ["a"] [{ fn "get" [] with isVirtual }]]
def usesGetter : List Use := [.make "Value", .field "Value" "a", .callOn "Value" (id "get" [])]

def shapes (areas : List Method) : Program :=
  [cls "Shape" [] [] [vdtor, vfn "area" []],
   { cls "Square" [pub "Shape"] ["side"] areas with constructed := true }]
def usesShapes : List Use :=
  [.make "Square", .callOn "Square" (id "area" []), .callVia "Shape" (id "area" [])]
/-- `Disc` inherits `area`; the client makes one and calls on it. -/
def disc (areas : List Method) : Program :=
  [cls "Figure" [] [] [vdtor, { vfn "area" [] with value := 4 }], cls "Disc" [pub "Figure"] ["radius"] areas]
/-- The client calls on an object of its own and through the library's. -/
def ofShapes (c name : String) (old new : List Method) : Edit iface :=
  edit ("class_virtual/" ++ c) name (shapes old) (shapes new) usesShapes

def cloning (result : String) : Program :=
  [{ cls "Item" [] ["id"] [vdtor, { vfn "clone" [] with returns := some "Item" }] with
      constructed := true },
   { cls "Named" [pub "Item"] ["extra"] [{ fn "clone" [] with returns := some result }] with
      constructed := true }]

/-- `Part` is the second base of `Work`: the two pointers differ. -/
def working (result : String) (part : List Method := [vdtor]) : Program :=
  [cls "Part" [] ["part"] part,
   cls "Maker" [] [] [vdtor, { vfn "make" [] with returns := some "Part" }],
   { cls "Work" [pub "Maker", pub "Part"] []
      [ctor, vfn "load", { fn "make" [] with returns := some result }] with
      constructed := true }]
def ofSecondBase (c name : String) (old new : List Method) : Edit iface :=
  edit ("class_virtual/" ++ c) name (working "Part" old) (working "Part" new)
    [.derive "Work" [id "load"]]

/-- `struct OBase { virtual int h(); virtual ~OBase(); };` -/
def overrides (saysOverride : Bool) : Program :=
  [cls "OBase" [] [] [vfn "h" [], vdtor],
   cls "ODer" [pub "OBase"] [] [{ fn "h" [] with saysOverride }]]

def timer : Decl := cls "Timer" [] [] [vdtor, vfn "tick"]

def virtuals : List (Edit iface) := [
  ofService "vfunc_appended" "derived_virtual_appended" (serviceMethods ++ [vfn "flush"]),
  ofService "vfunc_inserted" "derived_virtual_inserted"
    [vdtor, vfn "flush", vfn "open", fn "status", vfn "close"],
  ofDevice "vfunc_removed" "called_virtual_removed" [vfn "write"] callsDevice,
  ofDevice "vfunc_reordered" "called_virtuals_reordered" [vfn "write", vfn "read"] callsDevice,
  -- The slot holds `read(double)`; what the client calls through it is
  -- `read(int)`. The argument converts, so the source still finds it.
  ofDevice "vfunc_signature_changed" "called_virtual_parameter_retyped"
    [vfn "read" [.double], vfn "write"] callsDevice,
  ofService "vfunc_exception_spec_change" "derived_virtual_became_noexcept"
    [vdtor, { vfn "open" with isNoexcept := true }, fn "status", vfn "close"],
  ofService "vfunc_became_pure" "derived_virtual_became_pure"
    [vdtor, { vfn "open" with pure := true }, fn "status", vfn "close"],
  ofService "method_became_virtual" "derived_method_became_virtual"
    [vdtor, vfn "open", vfn "status", vfn "close"],
  ofService "method_became_nonvirtual" "derived_method_became_nonvirtual"
    [vdtor, vfn "open", fn "status", fn "close"],
  ofHook "vfunc_lost_pure" "derived_virtual_lost_pure" [vdtor, { vfn "next" with pure := true }]
    [vdtor, vfn "next"] (id "next"),
  ofHook "pure_vfunc_added" "derived_pure_virtual_added" [vdtor, { vfn "next" with pure := true }]
    [vdtor, { vfn "next" with pure := true }, { vfn "prev" with pure := true }] (id "next"),
  ofHook "final_specifier_change" "derived_virtual_became_final" [vdtor, vfn "accept"]
    [vdtor, { vfn "accept" with isFinal := true }] (id "accept"),
  ofHook "virtual_dtor_added" "derived_destructor_became_virtual" [dtor, vfn "run"]
    [vdtor, vfn "run"] (id "run"),
  ofHook "virtual_dtor_removed" "derived_destructor_became_nonvirtual" [vdtor, vfn "run"]
    [dtor, vfn "run"] (id "run"),
  edit "class_virtual/vfunc_return_covariant" "named_override_became_covariant" (cloning "Item")
    (cloning "Named") [.callVia "Named" (id "clone" []), .upcast "Named" "Item"],
  edit "class_virtual/vfunc_return_covariant" "derived_override_covariant_adjusted"
    (working "Part") (working "Work") [.derive "Work" [id "load"]],
  ofSecondBase "vfunc_appended" "second_base_virtual_appended" [vdtor] [vdtor, vfn "paint"],
  ofSecondBase "vfunc_inserted" "second_base_virtual_inserted" [vdtor, vfn "paint"]
    [vdtor, vfn "ink", vfn "paint"],
  ofShapes "override_added" "shape_override_added" [] [fn "area" []],
  edit "class_virtual/override_added" "disc_override_answers" (disc [])
    (disc [{ fn "area" [] with value := 9 }]) [.make "Disc", .callOn "Disc" (id "area" [])],
  ofShapes "override_removed" "shape_override_removed" [fn "area" []] [],
  -- `override` is checked against the base and leaves nothing behind.
  edit "class_virtual/override_specifier_change" "override_specifier_removed"
    (overrides true) (overrides false) [.make "ODer", .callVia "OBase" (id "h" [])],
  ofPlugin "key_function_change" "constructed_key_function_inlined" (fun d =>
    { d with methods := [{ vfn "start" with inline := true }, fn "stop"] }),
  ofPlugin "vtable_symbol_visibility" "constructed_class_hidden" (fun d =>
    { d with hidden := true }),
  edit "class_virtual/became_polymorphic" "used_class_became_polymorphic" (getter false)
    (getter true) usesGetter,
  edit "class_virtual/lost_polymorphism" "used_class_lost_polymorphism" (getter true)
    (getter false) usesGetter,
  edit "class_virtual/polymorphic_class_added" "polymorphic_class_added_beside" (getter false)
    (getter false ++ [timer]) usesGetter]

def edits : List (Edit iface) := inheritance ++ virtuals

end AbiLean.ApiBasis.Class
