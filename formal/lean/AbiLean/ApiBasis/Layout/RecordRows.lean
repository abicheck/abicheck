import AbiLean.ApiBasis.Layout.Record

/-!
# The `struct` rows

One `Decl` per fixture of `abiforge/model/api_basis/layout_records.py`, and
one edited `Decl` per edit. A few rows name operators of older seeds, for a
class whose pinned client there already shows the outcome.
-/
namespace AbiLean.ApiBasis.Record

def num (name : String) (size : Nat) : Member := { name, rep := .signed, size }
def int32 (name : String) : Member := num name 4
def bitsOf (name : String) (width : Nat) : Member :=
  { name, rep := .unsigned, size := 4, bits := some width }
def barrier : Member := bitsOf "" 0
def chars (name : String) (count : Nat) : Member :=
  { name, rep := .signed, size := 1, count }

/-- The library fills the client's array of records and sums it. -/
def filled (members : List Member) : Decl := { members, functions := ["fill", "sum"] }

/-- The client stores records and reads and writes *fields*. -/
def touches (fields : List String) : List Use :=
  [.store, .call "fill", .call "sum"] ++ fields.flatMap fun f => [.read f, .write f]

def packet : List Member := [int32 "id", num "kind" 2, int32 "length"]
def frame : List Member := [int32 "id", num "kind" 2, num "flags" 2, int32 "length"]
def entry : List Member := [num "id" 8, int32 "kind", num "flags" 2]
def flags : List Member := [int32 "a", int32 "b", int32 "c"]
def bits : List Member := [bitsOf "a" 8, bitsOf "b" 8, int32 "c"]
def label (n : Nat) : List Member := [int32 "id", chars "text" n, int32 "hash"]
def raw : List Member := [chars "tag" 1, chars "raw" 4]
def ticket : List Member := [int32 "id", int32 "price"]
def node (to : String) : List Member :=
  [{ name := "owner", rep := .pointer to, size := 8 }, int32 "value"]

/-- `struct Tv { int a; };`, and the `~Tv();` the edit declares. -/
def tv (special : List ApiBasis.Member) : Decl :=
  { filled [int32 "a"] with tag := "Tv", special }
def tvDtor : ApiBasis.Member :=
  { role := .dtor, fn := { scope := ["Tv"], name := "~Tv", ret := .void, member := true } }
/-- `struct rec { int id; double weight; char tag[8]; };`, `c_core`. -/
def rec : List Member := [int32 "id", { num "weight" 8 with rep := .float }, chars "tag" 8]

def edit (cls name : String) (old new : Decl) (uses : List Use) : Edit iface :=
  { cls := "struct/" ++ cls, edit := name, old, new, uses }

/-- An edit of the member list alone. -/
def members (cls name : String) (old new : List Member) (reads : List String) : Edit iface :=
  edit cls name (filled old) (filled new) (touches reads)

def ofPacket (cls name : String) (new : List Member) : Edit iface :=
  members cls name packet new ["id", "kind", "length"]
def ofEntry (cls name : String) (new : List Member) : Edit iface :=
  members cls name entry new ["id", "kind", "flags"]
def ofLabel (cls name : String) (n : Nat) : Edit iface :=
  members cls name (label 6) (label n) ["id", "text", "hash"]

/-- `struct Bits { unsigned a, b, c; unsigned char tail; }`, `c_layout`. -/
def unit (a b c : Member) (before after : List Member) : List Member :=
  [a] ++ before ++ [b] ++ after ++ [c, { chars "tail" 1 with rep := .unsigned }]
def ofUnit (cls name : String) (old new : List Member) : Edit iface :=
  members cls name old new ["a", "b", "c", "tail"]
def a (w : Nat) : Member := bitsOf "a" w
def b : Member := bitsOf "b" 16
def c : Member := bitsOf "c" 3

def edits : List (Edit iface) := [
  ofPacket "insert_head_shifts" "used_member_inserted_first" (int32 "version" :: packet),
  ofPacket "insert_middle_shifts" "used_member_inserted_before_last"
    [int32 "id", num "kind" 2, int32 "flags", int32 "length"],
  ofPacket "insert_middle_absorbed" "used_member_inserted_in_gap" frame,
  ofPacket "insert_tail_shifts" "used_record_member_appended" (packet ++ [int32 "checksum"]),
  ofEntry "insert_tail_absorbed" "used_record_member_appended_in_padding"
    (entry ++ [num "extra" 2]),
  ofPacket "remove_head_shifts" "used_first_member_removed" (packet.drop 1),
  ofPacket "remove_middle_shifts" "used_middle_member_removed" [int32 "id", int32 "length"],
  members "remove_middle_absorbed" "used_middle_member_removed_into_gap" frame packet
    ["id", "kind", "flags", "length"],
  ofPacket "remove_tail_shifts" "used_last_member_removed" (packet.take 2),
  ofEntry "remove_tail_absorbed" "used_last_member_removed_into_padding" (entry.take 2),
  ofPacket "reorder" "used_members_reordered" packet.reverse,
  ofPacket "retype_grows" "used_member_widened" (num "id" 8 :: packet.drop 1),
  ofPacket "retype_shrinks" "used_member_narrowed" (packet.take 2 ++ [num "length" 2]),
  members "retype_align_only" "used_member_aligned" raw
    [chars "tag" 1, { chars "raw" 4 with align := 4 }] ["tag", "raw"],
  members "retype_same_layout" "used_member_became_float" [int32 "value"]
    [{ int32 "value" with rep := .float }] ["value"],
  ofLabel "array_grow_shifts" "used_array_grown" 12,
  ofLabel "array_grow_absorbed" "used_array_grown_into_padding" 8,
  ofLabel "array_shrink_shifts" "used_array_shrunk" 2,
  ofLabel "array_shrink_absorbed" "used_array_shrunk_into_padding" 5,
  members "field_to_bitfield" "used_member_became_bitfield" flags
    [int32 "a", { int32 "b" with bits := some 8 }, int32 "c"] ["a", "b", "c"],
  members "bitfield_to_field" "used_bitfield_became_member" bits
    [{ int32 "a" with rep := .unsigned }, bitsOf "b" 8, int32 "c"] ["a", "b", "c"],
  members "bitfield_width_absorbed" "used_bitfield_widened_in_unit" bits
    [bitsOf "a" 8, bitsOf "b" 12, int32 "c"] ["a", "b", "c"],
  ofUnit "bitfield_width_shifts" "bitfield_width_1_to_7" (unit (a 1) b c [] [])
    (unit (a 7) b c [] []),
  ofUnit "bitfield_barrier_shifts" "bitfield_barrier_inserted_before_7" (unit (a 7) b c [] [])
    (unit (a 7) b c [barrier] []),
  ofUnit "bitfield_barrier_absorbed" "bitfield_barrier_removed_after_16"
    (unit (a 16) b c [] [barrier]) (unit (a 16) b c [] []),
  ofPacket "member_rename" "used_member_renamed" 
    [int32 "id", num "kind" 2, { int32 "size" with means := "length" }],
  members "member_cv_change" "used_member_became_const" ticket
    [int32 "id", { int32 "price" with isConst := true }] ["id", "price"],
  members "member_access_change" "used_member_became_private" ticket
    [int32 "id", { int32 "price" with access := .priv }] ["id", "price"],
  edit "pointee_rename" "used_member_pointee_renamed" (filled (node "LyOwner"))
    (filled (node "LyHolder")) [.store, .call "fill", .readMutable "owner" "LyOwner"],
  edit "packing_change" "used_record_packed" (filled packet)
    { filled packet with packed := true } (touches ["id", "kind", "length"]),
  edit "record_align_change" "used_record_overaligned" (filled packet)
    { filled packet with alignas := 16 } (touches ["id", "kind", "length"]),
  edit "record_kind_change" "used_record_became_union" (filled [int32 "code", int32 "value"])
    { filled [int32 "code", int32 "value"] with key := .union }
    [.store, .call "fill", .read "value"],
  edit "record_opaque" "used_record_became_opaque" (filled packet)
    { filled packet with visible := false } (touches ["id", "kind", "length"]),
  edit "record_defined" "used_opaque_record_defined"
    { filled [int32 "id"] with visible := false } (filled [int32 "id"])
    [.call "fill", .call "sum", .name .struct],
  edit "declaration_text_only" "used_record_declared_later" (filled (node "LyOwner"))
    (filled (node "LyOwner")) [.store, .call "fill", .readMutable "owner" "LyOwner"],
  edit "record_triviality_change" "by_value_struct_became_nontrivial" (tv []) (tv [tvDtor])
    [.byValue, .call "sum", .read "a"],
  edit "record_removed" "record_removed" (filled [chars "a" 1, int32 "b"])
    { members := [], declared := false } (touches ["a", "b"]),
  -- The client prints the bytes of the whole record.
  edit "insert_tail_shifts" "struct_append_field" (filled rec)
    (filled (rec ++ [num "extra" 8])) [.dump, .call "fill"]]

/-- No old client names the new record: it goes on using `struct ctx`. -/
def ctx : String × Decl := ("ctx", { members := [chars "a" 1, int32 "b"], functions := ["ctx_a"] })
def beside : List (Edit iface.named) := [
  { cls := "struct/record_added", edit := "record_added", old := [ctx]
    new := [ctx, ("pt", { members := [int32 "q"], functions := ["pt_q"] })]
    uses := [("ctx", .store), ("ctx", .write "a"), ("ctx", .call "ctx_a")] }]

/-! ## What the rows rest on, for every record -/

/-- Appending a member changes the record of every client that stores one,
unless it lands in the tail padding: the size decides. -/
theorem appended_member (ms : List Member) (m : Member) (uses : List Use)
    (used : .store ∈ uses) (ne : (filled (ms ++ [m])).size ≠ (filled ms).size) :
    iface.old (filled ms) (filled (ms ++ [m])) uses = .breaks :=
  resized_record_breaks _ _ _ used (fun h => ne (congrArg Prod.fst h))

/-- Hiding a definition moves nothing: it keeps every built client. -/
theorem opaque_keeps (d : Decl) (uses : List Use) :
    iface.old d { d with visible := false } uses = .keeps :=
  direct_same_keeps _ _ _ _ _ (fun q => by cases q <;> rfl) _

/-- And rejects every source that needs a complete type. -/
theorem opaque_rejects (d : Decl) (uses : List Use) (used : .store ∈ uses) :
    iface.new d { d with visible := false } uses = .rejects :=
  iface.ill_formed_use_rejects _ _ _ .store used (by simp [iface, Interface.direct, Decl.run])

end AbiLean.ApiBasis.Record
