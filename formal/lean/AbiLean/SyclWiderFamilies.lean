import AbiLean.SyclHostSlots

/-
Further families of SYCL host-interface types: the standard wrappers over SYCL
types, callables, errors, properties, the migrations between kinds of memory, and
the DPC++ extensions with public types. `abiforge/model/sycl_wider_families.py`
spells the same states in the same order.

Layouts are those of DPC++ 2026.2 and libstdc++ on x86-64, compared with the
compiler for every cell like those of `SyclHostSlots`.
-/

namespace AbiLean.SyclHostSlots

/-- libstdc++ gives a wrapper its size from its argument's. -/
def optional (held : Layout) : Layout :=
  { size := held.size + held.align, align := held.align }

def twice (held : Layout) : Layout := { held with size := 2 * held.size, dataSize := 2 * held.size }

/-- The layouts of `std::string` and `std::function`. -/
def buffered : Layout := words 4

def sequence (element : String) : State := typed "std::vector" [element] (words 3)

def standardString : State := { typed "std::string" [] buffered with tag := true }

def callable (signature : String) : State := typed "std::function" [signature] buffered

def extension (name : String) (layout : Layout) : State := typed name [] layout

def jointMatrix (element use rows layout : String) : State :=
  typed "joint_matrix" ["sub_group", element, use, rows, "8", layout] empty

def eventLayout : Layout := words 2

def widerFamilies : List Family := [
  ⟨"memory", [
    typed "buffer" ["float"] (buffer 1), pointer "float *" "float",
    pointer "const float *" "float" true, typed "span" ["float"] (words 2).trivial,
    typed "span" ["const float"] (words 2).trivial, sequence "float",
    typed "accessor" ["float"] (words 4), typed "host_accessor" ["float"] (words 4),
    typed "multi_ptr" ["float", "global_space", "yes"] (words 1).trivial]⟩,
  ⟨"container", [
    sequence "device", sequence "queue", sequence "event", sequence "kernel_id",
    sequence "aspect", sequence "float *", sequence "buffer<float, 1>",
    sequence "buffer<float, 1>",
    -- The allocator is a member beside the three pointers.
    typed "std::vector" ["float", "usm_allocator<float, shared>"] (words 10)]⟩,
  ⟨"ownership", [
    handle "queue", typed "std::optional" ["queue"] (optional (words 2)),
    handle "std::shared_ptr" ["queue"], typed "std::unique_ptr" ["queue"] (words 1),
    typed "std::reference_wrapper" ["queue"] (words 1).trivial,
    pointer "queue *" "queue"]⟩,
  ⟨"completion", [
    typed "event" [] eventLayout, sequence "event", handle "std::future" ["event"],
    typed "std::optional" ["event"] (optional eventLayout),
    typed "std::pair" ["event", "event"] (twice eventLayout),
    typed "std::tuple" ["event", "event"] (twice eventLayout),
    typed "std::array" ["event", "2"] (twice eventLayout),
    typed "device_event" [] (words 1).trivial]⟩,
  ⟨"command_group", [
    callable "void(handler &)", pointer "void (*)(handler &)" "void(handler &)",
    callable "void(queue &)", callable "event(queue &)",
    typed "async_handler" [] buffered, callable "void(exception_list)"]⟩,
  ⟨"selector", [
    callable "int(const device &)", pointer "int (*)(const device &)" "int(const device &)",
    typed "device" [] (words 1), sequence "aspect",
    -- A vtable pointer and a shared pointer.
    typed "filter_selector" [] (words 3)]⟩,
  ⟨"error", [
    typed "exception" [] (words 8), plain "errc" (scalar 4),
    typed "std::error_code" [] (words 2).trivial, typed "std::exception_ptr" [] (words 1),
    typed "exception_list" [] (words 3), standardString]⟩,
  ⟨"property", [
    typed "property_list" [] (words 4), typed "queue::in_order" [] empty,
    typed "queue::enable_profiling" [] empty, typed "buffer::use_host_ptr" [] empty,
    typed "buffer::use_mutex" [] (words 3), typed "no_init" [] empty,
    typed "empty_properties" [] empty]⟩,
  ⟨"reduction_operator", [
    typed "plus" ["float"] empty, typed "std::plus" ["float"] empty,
    typed "plus" [] empty, typed "plus" ["void"] empty,
    typed "multiplies" ["float"] empty, typed "minimum" ["float"] empty,
    typed "maximum" ["float"] empty]⟩,
  ⟨"info", [
    standardString, sequence "size_t", sequence "memory_order",
    plain "uint32_t" (scalar 4), plain "uint64_t" (scalar 8), plain "bool" (scalar 1),
    typed "range" ["3"] (words 3).trivial, typed "id" ["3"] (words 3).trivial]⟩,
  ⟨"bindless", [
    -- Three extents and five 4-byte members; a class for the purpose of layout,
    -- because the members have initializers.
    extension "image_descriptor" { (words 6).trivial with dataSize := 44 },
    extension "image_mem_handle" (words 1).trivial, handle "image_mem",
    extension "sampled_image_handle" (words 1).trivial,
    extension "unsampled_image_handle" (words 1).trivial,
    extension "bindless_image_sampler" (marray 4 10),
    extension "external_mem" (words 1).trivial,
    extension "external_semaphore" (words 2).trivial]⟩,
  ⟨"graph", [
    handle "command_graph", handle "command_graph" ["modifiable"],
    handle "command_graph" ["executable"], handle "node", plain "node_type" (scalar 4),
    handle "dynamic_parameter" ["float *"], handle "dynamic_command_group"]⟩,
  ⟨"annotated", [
    typed "annotated_ptr" ["int"] (words 1).trivial,
    typed "annotated_ptr" ["int", "empty_properties"] (words 1).trivial,
    typed "annotated_ptr" ["float"] (words 1).trivial,
    typed "annotated_ptr" ["const int"] (words 1).trivial,
    { typed "annotated_ref" ["int"] (words 1) with copyable := false },
    pointer "int *" "int"]⟩,
  ⟨"work_group_memory", [
    typed "work_group_memory" ["int"] (words 2).trivial,
    typed "work_group_memory" ["int", "empty_properties"] (words 2).trivial,
    typed "work_group_memory" ["int[]"] (words 2).trivial,
    typed "work_group_memory" ["int[4]"] (words 2).trivial,
    typed "work_group_memory" ["float"] (words 2).trivial,
    typed "dynamic_work_group_memory" ["int[]"] (words 4),
    typed "local_accessor" ["int"] (words 4)]⟩,
  ⟨"matrix", [
    jointMatrix "float" "a" "8" "row_major", jointMatrix "half" "a" "8" "row_major",
    jointMatrix "float" "b" "8" "row_major", jointMatrix "float" "a" "4" "row_major",
    jointMatrix "float" "a" "8" "packed", plain "matrix::use" (scalar 4),
    plain "matrix::layout" (scalar 4)]⟩]

/-- The whole space. -/
def allFamilies : List Family := families ++ widerFamilies

theorem wider_family_sizes : widerFamilies.map cells =
    [1656, 1686, 710, 1318, 710, 482, 710, 996, 996, 1282, 1318, 984, 690, 996,
     974] := by decide

theorem whole_space_size : (allFamilies.map cells).sum = 40990 := by decide

/-- Family names are distinct, so a cell's name determines its cell. -/
theorem family_names_distinct : (allFamilies.map Family.name).Nodup := by decide

/-- In every family, two states that name one type have one layout and
one ABI tag. With `respelling_silent`, no respelling in the space changes anything. -/
theorem respellings_share_layout :
    ∀ family ∈ allFamilies, ∀ a ∈ family.states, ∀ b ∈ family.states,
      canonical a.spelled = canonical b.spelled →
        a.layout = b.layout ∧ a.tag = b.tag := by
  decide

/-! ### Migrations -/

/-- A migration between types with different names breaks every encoded slot. The
common ones are in the space: `buffer` to a pointer, an accessor or a span, one
event to a vector of events, and a queue to a handler, a context or a device. -/
theorem migration_breaks_encoded (old new : State)
    (types : (canonical old.spelled).name ≠ (canonical new.spelled).name) :
    impact .encoded old new = .binaryBreak := by
  rw [encoded_break_iff]
  exact fun same => types (congrArg Spelling.name same)

/-- Wrapping a SYCL object that is not empty in `std::optional` moves whatever
follows it. -/
theorem optional_moves_members (held : State) (wrapper : State)
    (aligned : 0 < held.layout.align)
    (wraps : wrapper.layout = optional held.layout) :
    impact .contained held wrapper = .binaryBreak := by
  rw [binary_break_iff]
  intro ⟨_, kept, _⟩
  have sizes := (kept (Or.inl rfl)).1
  rw [wraps] at sizes
  simp only [optional] at sizes
  omega

end AbiLean.SyclHostSlots
