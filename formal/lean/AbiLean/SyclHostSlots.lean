/-
What an edit of one type in a public SYCL 2020 host interface does to a client.

A library publishes SYCL types in slots: a parameter, a result, a field. This
file states when two spellings name one type, where each slot puts the type in
the binary interface, and what an old client can still do. It then enumerates
the closed space that `abiforge/model/sycl_space.py` compiles.

Sizes are those of DPC++ 2026.2 on x86-64. They are inputs of the model: the
compiler probes of `abiforge/run/sycl_host_slots.py` compare each of them with
the compiler's value.
-/

namespace AbiLean.SyclHostSlots

/-! ## Types and their spellings -/

/-- A named type as a header writes it. -/
structure Spelling where
  name : String
  args : List String := []
  deriving DecidableEq, Repr

/-- The arguments a template gets: those written, then the defaults of the rest.
`defaults` has one entry for each parameter. -/
def complete (defaults given : List String) : List String :=
  given ++ defaults.drop given.length

/-- Writing out any number of the defaulted arguments names the same type. -/
theorem written_defaults (defaults given : List String) (count : Nat) :
    complete defaults (given ++ (defaults.drop given.length).take count)
      = complete defaults given := by
  unfold complete
  rw [List.append_assoc]
  congr 1
  rw [List.length_append, ← List.drop_drop, List.length_take]
  generalize defaults.drop given.length = rest
  by_cases h : count ≤ rest.length
  · rw [Nat.min_eq_left h, List.take_append_drop]
  · have h' : rest.length ≤ count := by omega
    rw [Nat.min_eq_right h', List.take_of_length_le h', List.drop_length,
      List.append_nil]

/-- Template parameters' defaults, `""` where an argument is mandatory. -/
def defaults : String → List String
  | "buffer" => ["", "1", "buffer_allocator"]
  | "accessor" => ["", "1", "read_write", "device"]
  | "host_accessor" => ["", "1", "read_write"]
  | "local_accessor" => ["", "1"]
  | "span" => ["", "dynamic"]
  | "item" => ["1", "true"]
  | "atomic_ref" => ["", "", "", "generic_space"]
  | "usm_allocator" => ["", "", "0"]
  | "multi_ptr" => ["", "", "legacy"]
  | "std::plus" => ["void"]
  | "command_graph" => ["modifiable"]
  | "annotated_ptr" | "work_group_memory" => ["", "empty_properties"]
  | _ => []

/-- The standard's aliases, one step. A template argument that a wrapper takes is
written canonically here: `std::vector<buffer<float>>` holds `buffer<float, 1>`. -/
def unalias : Spelling → Spelling
  | ⟨"float4", []⟩ => ⟨"vec", ["float", "4"]⟩
  | ⟨"global_ptr", [element, decorated]⟩ =>
      ⟨"multi_ptr", [element, "global_space", decorated]⟩
  | ⟨"plus", args⟩ => ⟨"std::plus", args⟩
  | ⟨"async_handler", []⟩ => ⟨"std::function", ["void(exception_list)"]⟩
  | other => other

/-- The type a spelling names, and so what a mangled name encodes. -/
def canonical (spelled : Spelling) : Spelling :=
  let target := unalias spelled
  ⟨target.name, complete (defaults target.name) target.args⟩

/-! ## Layout -/

structure Layout where
  size : Nat
  align : Nat
  /-- The size without the tail padding that a derived class reuses; 0 for an
  empty class (Itanium C++ ABI 2.4, `dsize`). -/
  dataSize : Nat := size
  /-- Returned in registers. A class that is not trivial for the purposes of
  calls is returned through a hidden pointer (Itanium C++ ABI 3.1.3.1). Types of
  one size here also have one register class. -/
  registers : Bool := false
  deriving DecidableEq, Repr

def words (count : Nat) : Layout := { size := 8 * count, align := 8 }

def Layout.trivial (layout : Layout) : Layout := { layout with registers := true }

def scalar (size : Nat) : Layout := { size, align := size, registers := true }

/-- `vec<T, 3>` has the size and alignment of `vec<T, 4>` (SYCL 2020 4.14.2.6). -/
def vec (element count : Nat) : Layout :=
  scalar (element * (if count = 3 then 4 else count))

def marray (element count : Nat) : Layout :=
  { size := element * count, align := element, registers := true }

/-! ## The states of each family -/

structure State where
  spelled : Spelling
  layout : Layout
  /-- A function can take and return it by value. -/
  copyable : Bool := true
  /-- Another record can derive from it. -/
  isClass : Bool := true
  /-- What a pointer points to: the unqualified type, and whether it is const. -/
  pointee : Option (String × Bool) := none
  /-- The type carries an ABI tag, as libstdc++'s `std::string` does. The name of a
  function or variable whose signature does not show the type takes the tag. -/
  tag : Bool := false
  deriving Repr

def handle (name : String) (args : List String := []) : State :=
  { spelled := ⟨name, args⟩, layout := words 2 }

def typed (name : String) (args : List String) (layout : Layout) : State :=
  { spelled := ⟨name, args⟩, layout }

def plain (name : String) (layout : Layout) : State :=
  { spelled := ⟨name, []⟩, layout, isClass := false }

def pointer (spelled pointee : String) (const : Bool := false) : State :=
  { plain spelled (words 1).trivial with pointee := some (pointee, const) }

/-- The rank is the last member, and 4 bytes of padding follow it. -/
def buffer (rank : Nat) : Layout :=
  { words (4 + rank) with dataSize := 8 * (4 + rank) - 4 }

def empty : Layout := { size := 1, align := 1, dataSize := 0, registers := true }

structure Family where
  name : String
  states : List State

def families : List Family := [
  ⟨"runtime", [
    handle "queue", typed "device" [] (words 1), handle "context", handle "event",
    { spelled := ⟨"handler", []⟩, layout := words 22, copyable := false },
    handle "platform", handle "kernel", handle "kernel_id",
    typed "property_list" [] (words 4), typed "exception_list" [] (words 3),
    typed "async_handler" [] (words 4), typed "stream" [] (words 18),
    typed "kernel_handler" [] (words 1).trivial, typed "interop_handle" [] (words 6)]⟩,
  ⟨"usm", [
    pointer "float *" "float", pointer "const float *" "float" true,
    pointer "double *" "double", pointer "void *" "void",
    pointer "const void *" "void" true, pointer "float *const *" "float *" true,
    pointer "float **" "float *"]⟩,
  ⟨"dependencies", [
    typed "std::vector" ["event"] (words 3), handle "event",
    typed "span" ["event"] (words 2).trivial,
    typed "span" ["const event"] (words 2).trivial,
    typed "std::vector" ["device"] (words 3)]⟩,
  ⟨"buffer", [
    typed "buffer" ["float", "1"] (buffer 1), typed "buffer" ["float"] (buffer 1),
    typed "buffer" ["float", "1", "buffer_allocator"] (buffer 1),
    typed "buffer" ["float", "2"] (buffer 2), typed "buffer" ["double", "1"] (buffer 1),
    typed "buffer" ["const float", "1"] (buffer 1),
    typed "buffer" ["half", "1"] (buffer 1)]⟩,
  ⟨"span", [
    typed "span" ["float"] (words 2).trivial,
    typed "span" ["const float"] (words 2).trivial,
    typed "span" ["float", "4"] (words 1).trivial,
    typed "span" ["double"] (words 2).trivial]⟩,
  ⟨"element", [
    typed "half" [] (scalar 2), typed "bfloat16" [] (scalar 2), plain "float" (scalar 4),
    plain "double" (scalar 8), typed "std::complex" ["float"] (marray 4 2)]⟩,
  ⟨"accessor", [
    typed "accessor" ["float"] (words 4),
    typed "accessor" ["float", "1", "read_write"] (words 4),
    typed "accessor" ["float", "1", "read_write", "device"] (words 4),
    typed "accessor" ["float", "2"] (words 7),
    typed "accessor" ["const float", "1", "read"] (words 4),
    typed "accessor" ["float", "1", "read"] (words 4),
    typed "accessor" ["float", "1", "write"] (words 4),
    typed "accessor" ["double"] (words 4),
    typed "accessor" ["float", "1", "read_write", "host_task"] (words 4)]⟩,
  ⟨"host_accessor", [
    typed "host_accessor" ["float"] (words 4),
    typed "host_accessor" ["float", "1"] (words 4),
    typed "host_accessor" ["float", "2"] (words 7),
    typed "host_accessor" ["const float", "1", "read"] (words 4),
    typed "host_accessor" ["float", "1", "read"] (words 4)]⟩,
  ⟨"local_accessor", [
    typed "local_accessor" ["float"] (words 4),
    typed "local_accessor" ["float", "1"] (words 4),
    typed "local_accessor" ["float", "2"] (words 7),
    typed "local_accessor" ["const float"] (words 4),
    typed "local_accessor" ["int"] (words 4)]⟩,
  ⟨"index", [
    typed "range" ["1"] (words 1).trivial, typed "range" ["2"] (words 2).trivial,
    typed "range" ["3"] (words 3).trivial, typed "id" ["1"] (words 1).trivial,
    typed "id" ["2"] (words 2).trivial, typed "nd_range" ["1"] (words 3).trivial,
    typed "nd_range" ["2"] (words 6).trivial, typed "item" ["1"] (words 3).trivial,
    typed "item" ["1", "false"] (words 2).trivial, typed "nd_item" ["1"] empty,
    typed "h_item" ["1"] (words 6).trivial, typed "group" ["1"] (words 4).trivial,
    typed "sub_group" [] empty, plain "size_t" (words 1).trivial]⟩,
  ⟨"vector", [
    typed "vec" ["float", "4"] (vec 4 4), typed "float4" [] (vec 4 4),
    typed "vec" ["float", "8"] (vec 4 8), typed "vec" ["float", "3"] (vec 4 3),
    typed "vec" ["double", "4"] (vec 8 4), typed "vec" ["float", "1"] (vec 4 1),
    typed "marray" ["float", "4"] (marray 4 4),
    typed "marray" ["float", "8"] (marray 4 8),
    typed "marray" ["float", "3"] (marray 4 3)]⟩,
  ⟨"multi_ptr", [
    typed "multi_ptr" ["float", "global_space", "yes"] (words 1).trivial,
    typed "global_ptr" ["float", "yes"] (words 1).trivial,
    typed "multi_ptr" ["float", "global_space", "no"] (words 1).trivial,
    typed "multi_ptr" ["const float", "global_space", "yes"] (words 1).trivial,
    typed "multi_ptr" ["float", "local_space", "yes"] (words 1).trivial,
    typed "multi_ptr" ["float", "private_space", "yes"] (words 1).trivial,
    typed "multi_ptr" ["float", "generic_space", "yes"] (words 1).trivial]⟩,
  ⟨"enumeration", [
    plain "usm::alloc" (scalar 4), plain "backend" (scalar 1), plain "aspect" (scalar 4),
    plain "memory_order" (scalar 4), plain "memory_scope" (scalar 4),
    plain "access_mode" (scalar 4), plain "target" (scalar 4), plain "bundle_state" (scalar 1),
    plain "info::device_type" (scalar 4), plain "addressing_mode" (scalar 4),
    plain "info::event_command_status" (scalar 4),
    plain "info::partition_property" (scalar 8),
    plain "info::partition_affinity_domain" (scalar 8),
    plain "info::local_mem_type" (scalar 4), plain "info::fp_config" (scalar 4),
    plain "ext::oneapi::peer_access" (scalar 4)]⟩,
  ⟨"bundle", [
    handle "kernel_bundle" ["executable"], handle "kernel_bundle" ["input"],
    handle "kernel_bundle" ["object"], handle "device_image" ["executable"],
    handle "device_image" ["input"]]⟩,
  ⟨"allocator", [
    typed "usm_allocator" ["float", "shared"] (words 7),
    typed "usm_allocator" ["float", "host"] (words 7),
    typed "usm_allocator" ["double", "shared"] (words 7),
    typed "usm_allocator" ["float", "shared", "64"] (words 7)]⟩,
  ⟨"atomic_ref", [
    typed "atomic_ref" ["int", "relaxed", "device"] (words 1),
    typed "atomic_ref" ["int", "acq_rel", "device"] (words 1),
    typed "atomic_ref" ["int", "relaxed", "work_group"] (words 1),
    typed "atomic_ref" ["int", "relaxed", "device", "global_space"] (words 1),
    typed "atomic_ref" ["long", "relaxed", "device"] (words 1)]⟩,
  ⟨"image", [
    handle "unsampled_image" ["1"], handle "unsampled_image" ["2"],
    handle "sampled_image" ["2"], typed "image_sampler" [] (marray 4 3), handle "sampler",
    handle "unsampled_image_accessor" ["float4", "2", "read"],
    handle "sampled_image_accessor" ["float4", "2"],
    handle "host_unsampled_image_accessor" ["float4", "2", "read"],
    handle "host_sampled_image_accessor" ["float4", "2"]]⟩,
  ⟨"device_data", [
    { spelled := ⟨"specialization_id", ["int"]⟩, layout := { size := 4, align := 4 }, copyable := false },
    { spelled := ⟨"specialization_id", ["long"]⟩, layout := words 1, copyable := false },
    typed "device_global" ["int"] { words 2 with dataSize := 12 },
    handle "device_global" ["long"]]⟩]

/-! ## Slots

The variable slot is a pointer variable, `extern T *slot;`. A variable that holds
the type has a copy in a client that is not position-independent, so there the
type is `contained`.
-/

inductive Position
  | parameter | result | constructor | method | virtualMethod | field | base
  | variable | templateArgument | callback | inlineFunction | alias
  | referenceResult | pointerResult | staticMember | constMethod | operator
  | conversionOperator | templateInstance | functionObject | arrayField
  | bitfieldNeighbour | pointerField
  deriving DecidableEq, Repr

def Position.all : List Position :=
  [.parameter, .result, .constructor, .method, .virtualMethod, .field, .base,
   .variable, .templateArgument, .callback, .inlineFunction, .alias,
   .referenceResult, .pointerResult, .staticMember, .constMethod, .operator,
   .conversionOperator, .templateInstance, .functionObject, .arrayField,
   .bitfieldNeighbour, .pointerField]

theorem Position.all_complete (position : Position) : position ∈ Position.all := by
  cases position <;> decide

/-- What the binary interface holds of a slot's type. -/
inductive Holding
  /-- The exported name encodes the type. -/
  | encoded
  /-- A record has a member of the type, so its size and alignment place what
  follows. -/
  | contained
  /-- A class derives from the type, so its members can use the tail padding. -/
  | inherited
  /-- The callee writes the object and the caller reads it. -/
  | returned
  /-- Only its address crosses the boundary, under a name without the type. -/
  | addressed
  /-- As `addressed`, in a record's member, which has no exported name. -/
  | pointed
  /-- As `addressed`, and the client binds a const reference to it, which also
  takes a converted temporary. -/
  | referenced
  /-- The type is in the header alone. -/
  | sourceOnly
  deriving DecidableEq, Repr

def Position.holding : Position → Holding
  | .parameter | .constructor | .method | .virtualMethod | .templateArgument
  | .callback | .constMethod | .operator | .conversionOperator
  | .templateInstance | .functionObject => .encoded
  | .field | .arrayField | .bitfieldNeighbour => .contained
  | .base => .inherited
  | .result => .returned
  | .variable | .pointerResult | .staticMember => .addressed
  | .pointerField => .pointed
  | .referenceResult => .referenced
  | .inlineFunction | .alias => .sourceOnly

/-! ## What an old client can still do -/

/-- The slot has an exported name, and the name does not encode the type. -/
def Holding.named : Holding → Bool
  | .returned | .addressed | .referenced => true
  | _ => false

/-- An old client's call or data reference still resolves.

The client refers to the name. For a virtual method that is a client whose class
inherits the method, or a qualified call. An ordinary virtual call refers to a
vtable slot and still resolves. -/
def links (holding : Holding) (old new : State) : Prop :=
  (holding = .encoded → canonical old.spelled = canonical new.spelled) ∧
  (holding.named = true → old.tag = new.tag)

/-- An old client reads what the new library wrote where it expects it. -/
def reads (holding : Holding) (old new : Layout) : Prop :=
  (holding = .contained ∨ holding = .inherited ∨ holding = .returned →
    old.size = new.size ∧ old.align = new.align) ∧
  (holding = .inherited → old.dataSize = new.dataSize) ∧
  (holding = .returned → old.registers = new.registers)

/-- A client that names the slot's type still compiles. -/
def compiles (old new : Spelling) : Prop := canonical old = canonical new

instance (h : Holding) (a b : State) : Decidable (links h a b) :=
  inferInstanceAs (Decidable (_ ∧ _))
instance (h : Holding) (a b : Layout) : Decidable (reads h a b) :=
  inferInstanceAs (Decidable (_ ∧ _))
instance (a b : Spelling) : Decidable (compiles a b) :=
  inferInstanceAs (Decidable (_ = _))

/-- A pointer of the new type initializes one of the old type without a cast:
const is added, or the pointee becomes void ([conv.qual], [conv.ptr]). Class
types can add conversions of their own. The model has none of them, so it calls
such an edit a source break. -/
def converts (new old : State) : Bool :=
  match new.pointee, old.pointee with
  | some (source, sourceConst), some (target, targetConst) =>
      (!sourceConst || targetConst) && (source == target || target == "void")
  | _, _ => false

inductive Impact
  | none
  /-- The type changed, and a client that only reads the result still compiles. -/
  | converted
  | sourceBreak | binaryBreak
  deriving DecidableEq, Repr

def impact (holding : Holding) (old new : State) : Impact :=
  if links holding old new ∧ reads holding old.layout new.layout then
    if compiles old.spelled new.spelled then .none
    else if (holding = .returned ∨ holding = .referenced) ∧ converts new old = true then
      .converted
    else .sourceBreak
  else .binaryBreak

theorem binary_break_iff (holding : Holding) (old new : State) :
    impact holding old new = .binaryBreak ↔
      ¬ (links holding old new ∧ reads holding old.layout new.layout) := by
  unfold impact
  split
  · split
    · simp_all
    · split <;> simp_all
  · simp_all

/-- Two spellings of one type change nothing, wherever the type is. -/
theorem respelling_silent (holding : Holding) (old new : State)
    (same : canonical old.spelled = canonical new.spelled)
    (layout : old.layout = new.layout) (tag : old.tag = new.tag) :
    impact holding old new = .none := by
  simp [impact, links, reads, compiles, same, layout, tag]

/-- An encoded slot breaks old clients exactly when its type changes. -/
theorem encoded_break_iff (old new : State) :
    impact .encoded old new = .binaryBreak ↔
      canonical old.spelled ≠ canonical new.spelled := by
  simp [binary_break_iff, links, reads, Holding.named]

/-- No slot hides a changed type: a client that names it must be edited. -/
theorem changed_type_reported (holding : Holding) (old new : State)
    (changed : canonical old.spelled ≠ canonical new.spelled) :
    impact holding old new ≠ .none := by
  unfold impact
  split
  · simp only [compiles, changed, if_false]
    split <;> simp
  · simp

/-- A header-only slot never breaks an old binary. -/
theorem source_only_keeps_binaries (old new : State) :
    impact .sourceOnly old new ≠ .binaryBreak := by
  simp [binary_break_iff, links, reads, Holding.named]

/-- Only a result, by value or by const reference, can change its type and keep its
readers. -/
theorem converted_only_results (holding : Holding) (old new : State)
    (converted : impact holding old new = .converted) :
    (holding = .returned ∨ holding = .referenced) ∧ converts new old = true := by
  unfold impact at converted
  split at converted
  · split at converted
    · cases converted
    · split at converted
      · assumption
      · cases converted
  · cases converted

/-- A type that leaves the registers, or enters them, breaks a result even when
its size stays: `event` and `span<event>`. -/
theorem return_convention_breaks (old new : State)
    (moved : old.layout.registers ≠ new.layout.registers) :
    impact .returned old new = .binaryBreak := by
  simp [binary_break_iff, reads, moved]

/-- A base that loses its tail padding moves the derived members even when its
size stays: `device_global<int>` and `device_global<long>`. -/
theorem base_padding_breaks (old new : State)
    (moved : old.layout.dataSize ≠ new.layout.dataSize) :
    impact .inherited old new = .binaryBreak := by
  simp [binary_break_iff, reads, moved]

/-- `std::string make()` for `error make()` changes the exported name
(`4makeB5cxx11v`), so the old client does not start. -/
theorem tag_changes_name (holding : Holding) (old new : State)
    (named : holding.named = true) (tags : old.tag ≠ new.tag) :
    impact holding old new = .binaryBreak := by
  rw [binary_break_iff]
  exact fun kept => tags (kept.1.2 named)

/-- The answer depends on six bits of the pair, not on the family. -/
theorem six_bits_suffice (holding : Holding) (a b c d : State)
    (types : canonical a.spelled = canonical b.spelled ↔
      canonical c.spelled = canonical d.spelled)
    (sizes : (a.layout.size = b.layout.size ∧ a.layout.align = b.layout.align) ↔
      (c.layout.size = d.layout.size ∧ c.layout.align = d.layout.align))
    (ends : a.layout.dataSize = b.layout.dataSize ↔
      c.layout.dataSize = d.layout.dataSize)
    (returns : a.layout.registers = b.layout.registers ↔
      c.layout.registers = d.layout.registers)
    (conversions : converts b a = converts d c)
    (tags : a.tag = b.tag ↔ c.tag = d.tag) :
    impact holding a b = impact holding c d := by
  simp only [impact, links, reads, compiles, types, sizes, ends, returns, conversions, tags]

/-! ### The probe record: `struct { char lead; T slot; int tail; }` -/

def roundUp (offset align : Nat) : Nat := (offset + align - 1) / align * align

def slotOffset (layout : Layout) : Nat := roundUp 1 layout.align
def tailOffset (layout : Layout) : Nat := roundUp (slotOffset layout + layout.size) 4

/-- For a slot whose alignment is a positive multiple of 4 and whose size is a
multiple of 4, the offsets of the record around it determine both. A change of
either then moves a member that an old client reads. A smaller slot can change
inside the padding before `tail`. -/
theorem offsets_determine_layout (a b : Layout) (i j m n : Nat)
    (ai : a.align = 4 * (i + 1)) (bi : b.align = 4 * (j + 1))
    (am : a.size = 4 * m) (bn : b.size = 4 * n)
    (slots : slotOffset a = slotOffset b) (tails : tailOffset a = tailOffset b) :
    a.size = b.size ∧ a.align = b.align := by
  have offset : ∀ l : Layout, 0 < l.align → slotOffset l = l.align := by
    intro l positive
    unfold slotOffset roundUp
    rw [Nat.add_sub_cancel_left, Nat.div_self positive, Nat.one_mul]
  have ha := offset a (by omega)
  have hb := offset b (by omega)
  have aligns : a.align = b.align := by omega
  have sizes : a.size = b.size := by
    simp only [tailOffset, roundUp, ha, hb] at tails
    omega
  exact ⟨sizes, aligns⟩

/-! ## Transports -/

/-- How a parameter passes its type, as the Itanium name encodes it. -/
def transports : List (String × String) :=
  [("value", ""), ("lvalue", "R"), ("const_lvalue", "RK"), ("rvalue", "O"),
   ("pointer", "P"), ("const_pointer", "PK")]

theorem transports_distinct : (transports.map Prod.snd).Nodup := by decide

/-- A changed transport changes the name, whatever type it carries. -/
theorem transport_changes_name (before after type : String)
    (different : before ≠ after) : before ++ type ≠ after ++ type := by
  intro equal
  apply different
  have lists := congrArg String.data equal
  simp only [String.data_append] at lists
  exact String.ext (List.append_cancel_right lists)

/-! ## The enumerated space -/

/-- A function returns the slot's type by value, so the type must be copyable. -/
def Position.byValue : Position → Bool
  | .result | .conversionOperator => true
  | _ => false

def admitted (position : Position) (state : State) : Bool :=
  (!position.byValue || state.copyable) && (position != .base || state.isClass)

def edits (family : Family) (position : Position) : Nat :=
  let count := (family.states.filter (admitted position)).length
  count * (count - 1)

def transportEdits (family : Family) : Nat :=
  let count := match family.states.head? with
    | some state => if state.copyable then 6 else 5
    | none => 0
  count * (count - 1)

def cells (family : Family) : Nat :=
  (Position.all.map (edits family)).sum + transportEdits family

theorem space_size : (families.map cells).sum = 25482 := by decide

theorem family_sizes : families.map cells =
    [4164, 954, 490, 996, 306, 476, 1686, 490, 490,
     4190, 1686, 996, 5310, 490, 306, 490, 1686, 276] := by decide

/-! ## Export -/

def Impact.text : Impact → String
  | .none => "NO_CHANGE"
  | .converted => "COMPATIBLE_WITH_RISK"
  | .sourceBreak => "API_BREAK"
  | .binaryBreak => "BREAKING"

def Position.text : Position → String
  | .parameter => "parameter" | .result => "result" | .constructor => "constructor"
  | .method => "method" | .virtualMethod => "virtual_method" | .field => "field"
  | .base => "base" | .variable => "variable"
  | .templateArgument => "template_argument" | .callback => "callback"
  | .inlineFunction => "inline_function" | .alias => "alias"
  | .referenceResult => "reference_result" | .pointerResult => "pointer_result"
  | .staticMember => "static_member" | .constMethod => "const_method"
  | .operator => "operator" | .conversionOperator => "conversion_operator"
  | .templateInstance => "template_instance" | .functionObject => "function_object"
  | .arrayField => "array_field" | .bitfieldNeighbour => "bitfield_neighbour"
  | .pointerField => "pointer_field"

/-- One state, and a state that differs from it where a bit says so. -/
def witness (sameType sameSize sameEnd sameReturn convertible sameTag : Bool) :
    State × State :=
  (typed "a" [] (words 1) |> fun old => { old with pointee := some ("a", true) },
   { spelled := ⟨if sameType then "a" else "b", []⟩,
     layout := {
       size := if sameSize then 8 else 16, align := 8,
       dataSize := if sameEnd then 8 else 4, registers := !sameReturn },
     pointee := some (if convertible then "a" else "b", false),
     tag := !sameTag })

/-- `witness` stands for every pair with the same six bits. -/
theorem witness_answers (holding : Holding) (old new : State) :
    let pair := witness (decide (canonical old.spelled = canonical new.spelled))
      (decide (old.layout.size = new.layout.size ∧ old.layout.align = new.layout.align))
      (decide (old.layout.dataSize = new.layout.dataSize))
      (decide (old.layout.registers = new.layout.registers)) (converts new old)
      (decide (old.tag = new.tag))
    impact holding old new = impact holding pair.1 pair.2 := by
  apply six_bits_suffice
  · by_cases same : canonical old.spelled = canonical new.spelled <;>
      simp only [same, decide_true, decide_false, witness] <;> decide
  · by_cases same : old.layout.size = new.layout.size ∧
        old.layout.align = new.layout.align <;>
      simp [same, witness, words, typed]
  · by_cases same : old.layout.dataSize = new.layout.dataSize <;>
      simp [same, witness, words, typed]
  · by_cases same : old.layout.registers = new.layout.registers <;>
      simp [same, witness, words, typed]
  · cases converts new old <;> simp [witness, converts, typed]
  · by_cases same : old.tag = new.tag <;> simp [same, witness, typed]

end AbiLean.SyclHostSlots
