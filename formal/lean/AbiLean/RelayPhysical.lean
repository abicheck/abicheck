/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayImages
import AbiLean.RelayAddress

/-!
# From GNU ld inputs to placed relocation words

The import tables supply the writable slots, including those of relays.
File validation bounds the code of every winning target. Placement is
quantified over disjoint two-page reservations for the reachable names.
Initial words are arbitrary. Earlier writes survive a lookup failure.
-/
namespace AbiLean.RelayFiles
open GnuImage (Raw Image writable executable read)
open DsoCall (Words)
open DsoScope (First pick_some)
open NeededBinding (Client Import Definition Target Biases address matchesKey)
open RelayPatch (Request Location Write Plan Missing)
open RelayLink (Schedule ScheduleOK Requests link ready_iff requests_iff store)
open RelayAddress (Inside Fits emit physical)

variable {raw : Raw} {fs : List File} {i : Input} {s z : Schedule} {bias : Biases}
  {r : Request} {ps : List Write} {t : Target} {loc : Location}

private theorem client_word {app : Image} {c : Client} {x : Import}
    (meta : GnuTables.Executable app c) (mem : x ∈ c.imports) :
    x.got % 8 = 0 ∧ writable app x.got 8 = true := by
  obtain ⟨_,_,_,_,ok,rfl⟩ := meta
  obtain ⟨_,_,_,_,_,_,_,_,_,a,b,_⟩ := ok
  simp only [GnuTables.clientData,List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl
  · exact ⟨a.2.2.2.2.1,a.2.2.2.2.2.1⟩
  · exact ⟨b.2.2.2.2.1,b.2.2.2.2.2.1⟩

/-- The object that owns the write need not own the selected symbol. -/
def Requester (fs : List File) (i : Input) (r : Request) (img : Image) : Prop :=
  match r.requester with
  | none => img = i.app ∧ r.entry ∈ i.client.imports
  | some x => ∃ d f q, i.find x = some d ∧ f ∈ fs ∧ Valid f d ∧
      d.img = img ∧ d.task = some (q,r.entry)

theorem Inputs.request_word (input : Inputs raw fs i) (req : Requests i.world r) :
    Inside i.world.names r.slot ∧ r.slot.2 % 8 = 0 ∧
    ∃ img, Requester fs i r img ∧ writable img r.entry.got 8 = true := by
  rcases r with ⟨_|x,entry⟩
  · have mem : entry ∈ i.client.imports := req.2
    obtain ⟨lo,hi⟩ := input.2.2.2.2.1 _ mem
    obtain ⟨aligned,rw⟩ := client_word input.2.1 mem
    change Inside _ (none,entry.got) ∧ _
    exact ⟨⟨by omega,by omega⟩,aligned,i.app,⟨rfl,mem⟩,rw⟩
  · have named : x ∈ i.world.names := NeededGraph.mem_order.mpr req.1
    have mem := req.2
    change entry ∈ (((i.find x).map Object.jobs).getD ⟨[],[]⟩).imports at mem
    cases found : i.find x with
    | none => simp [found] at mem
    | some d =>
      obtain ⟨f,member,valid⟩ := input.2.2.1.member (First.member _ ((pick_some _ _ _).mp found))
      have meta := valid.2.1.2
      cases task : d.task with
      | none => simp [found,Object.jobs,task] at mem
      | some pair =>
        obtain ⟨q,y⟩ := pair
        simp [found,Object.jobs,task] at mem
        subst y
        rw [task] at meta
        obtain ⟨_,hi,aligned,rw⟩ := RelayTables.Forwarder.got_bounds meta.2
        change entry.got + 8 ≤ 8192 at hi
        exact ⟨⟨named,show entry.got < 8192 by omega⟩,aligned,d.img,⟨d,f,q,found,member,valid,rfl,task⟩,rw⟩

theorem Inputs.request_inside (input : Inputs raw fs i) (req : Requests i.world r) :
    Inside i.world.names r.slot := (input.request_word req).1

theorem Inputs.requests_inside (input : Inputs raw fs i) (sched : ScheduleOK i.world s) :
    ∀ x ∈ i.world.requests s, Inside i.world.names x.slot :=
  fun _ mem => input.request_inside ((requests_iff sched).mp mem)

theorem Inputs.fits (input : Inputs raw fs i) (sched : ScheduleOK i.world s)
    (ready : link i.world s = .ready ps) : Fits i.world.names ps := by
  intro p h
  have mem := List.mem_map_of_mem Write.request h
  rw [(ready_iff.mp ready).2.2.1] at mem
  exact input.requests_inside sched p.request mem

theorem Inputs.aligned_slot (input : Inputs raw fs i) (placed : RelayAddress.Admissible i.world.names bias)
    (req : Requests i.world r) :
    physical bias r.slot % 8 = 0 ∧ physical bias r.slot + 8 ≤ 2^47 := by
  obtain ⟨inside,aligned,_⟩ := input.request_word req
  exact RelayAddress.aligned_word placed inside aligned

private theorem code_range {d : Object} {f : File} {sym : Definition}
    (valid : Valid f d) (mem : sym ∈ d.lib.symbols) :
    0 < sym.size ∧ sym.value + sym.size ≤ 4096 ∧ executable d.img sym.value sym.size = true := by
  have bound := valid.2.2.2 sym mem
  have meta := valid.2.1.2
  cases task : d.task with
  | none =>
    rw [task] at meta
    obtain ⟨tab,_,checks,eq⟩ := meta.2
    rw [← eq] at mem
    have same : sym = GnuTables.symbol tab := List.mem_singleton.mp mem
    subst sym
    obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,size,rx⟩ := checks
    exact ⟨size,bound,rx⟩
  | some pair =>
    obtain ⟨q,y⟩ := pair
    rw [task] at meta
    obtain ⟨s,only,_,code,_⟩ := RelayTables.Forwarder.single meta.2
    change d.lib.symbols = [s] at only
    rw [only] at mem
    cases List.mem_singleton.mp mem
    exact code.2

/-- A selected definition has an executable byte interval in the file
chosen by the same SONAME lookup, within the first page of its mapping. -/
def MappedTarget (fs : List File) (i : Input) (t : Target) : Prop :=
  t.owner ∈ i.world.names ∧ 0 < t.sym.size ∧ t.sym.value + t.sym.size ≤ 4096 ∧
  ∃ d f, i.find t.owner = some d ∧ f ∈ fs ∧ Valid f d ∧ d.lib.name = t.owner ∧
    t.sym ∈ d.lib.symbols ∧ executable d.img t.sym.value t.sym.size = true

theorem Inputs.mapped_target (input : Inputs raw fs i) (mem : t ∈ i.world.targets) :
    MappedTarget fs i t := by
  obtain ⟨d,f,found,inFiles,valid,name,symbol,owner⟩ := target_file input mem
  obtain ⟨size,bound,rx⟩ := code_range valid symbol
  exact ⟨owner,size,bound,d,f,found,inFiles,valid,name,symbol,rx⟩

theorem MappedTarget.canonical (mapped : MappedTarget fs i t)
    (placed : RelayAddress.Admissible i.world.names bias) : address bias t < 2^47 := by
  obtain ⟨mem,_,bound,_⟩ := mapped
  exact RelayAddress.target_canonical placed mem (by omega)

/-- A symbolic hit at any location in a successful store corresponds to
a canonical absolute address of the actual selected file's symbol. -/
theorem physical_hit (input : Inputs raw fs i) (sched : ScheduleOK i.world s)
    (ready : link i.world s = .ready ps)
    (placed : RelayAddress.Admissible i.world.names bias) (w : Words)
    (hit : store ps loc = some t) :
    MappedTarget fs i t ∧ address bias t < 2^47 ∧
    emit bias w ps (physical bias loc) = some (address bias t) := by
  have mapped := input.mapped_target (RelayLink.store_closed ready hit)
  have fit := input.fits sched ready
  have inside : Inside i.world.names loc := by
    by_cases h : loc ∈ ps.map Write.slot
    · obtain ⟨p,mem,rfl⟩ := List.mem_map.mp h
      exact fit p mem
    · rw [store,RelayPatch.frame _ h] at hit
      contradiction
  refine ⟨mapped,mapped.canonical placed,?_⟩
  unfold store at hit
  rw [RelayAddress.agreement placed fit w inside,hit]

theorem physical_slot (input : Inputs raw fs i) (sched : ScheduleOK i.world s)
    (ready : link i.world s = .ready ps)
    (placed : RelayAddress.Admissible i.world.names bias) (w : Words)
    (req : Requests i.world r) :
    ∃ t, First (matchesKey r.entry) i.world.targets t ∧ store ps r.slot = some t ∧
      MappedTarget fs i t ∧ address bias t < 2^47 ∧
      emit bias w ps (physical bias r.slot) = some (address bias t) := by
  obtain ⟨t,first,hit⟩ := (ready_iff.mp ready).2.2.word
    (RelayLink.unique input.clean sched) (fun _ => none) ((requests_iff sched).mpr req)
  exact ⟨t,first,hit,physical_hit input sched ready placed w hit⟩

/-- Any other valid relocation schedule writes the same absolute words
on success. The lookup order of the global scope remains unchanged. -/
theorem physical_reorder (input : Inputs raw fs i)
    (left : ScheduleOK i.world s) (right : ScheduleOK i.world z)
    (ready : link i.world s = .ready ps)
    (placed : RelayAddress.Admissible i.world.names bias) :
    ∃ qs, link i.world z = .ready qs ∧ ∀ w, emit bias w ps = emit bias w qs := by
  obtain ⟨qs,other,same⟩ := RelayLink.reorder input.clean left right ready
  exact ⟨qs,other,fun w => RelayAddress.emit_eq placed (input.fits left ready)
    (input.fits right other) w (same _)⟩

/-- Failure preserves every unprocessed word, beginning with the failing
request. Only the selected prefix has a concrete target for each write. -/
theorem physical_partial (input : Inputs raw fs i) (sched : ScheduleOK i.world s)
    (failure : link i.world s = .symbol ps r)
    (placed : RelayAddress.Admissible i.world.names bias) (w : Words) :
    ∃ pre post, i.world.requests s = pre ++ r :: post ∧
      Plan i.world.targets pre ps ∧ Missing i.world.targets r ∧
      (∀ p ∈ ps, MappedTarget fs i p.target ∧ address bias p.target < 2^47 ∧
        emit bias w ps (physical bias p.slot) = some (address bias p.target)) ∧
      ∀ x ∈ r :: post, emit bias w ps (physical bias x.slot) = w (physical bias x.slot) := by
  obtain ⟨pre,post,eq,plan,miss,prior,later⟩ :=
    RelayAddress.partial_state placed (input.requests_inside sched) w
      (RelayLink.symbol_iff.mp failure).2.2 (RelayLink.unique input.clean sched)
  refine ⟨pre,post,eq,plan,miss,?_,later⟩
  intro p mem
  have mapped := input.mapped_target (First.member _ (plan.2 p mem))
  exact ⟨mapped,mapped.canonical placed,prior p mem⟩

private theorem one_definition {d : Object} {f : File} (valid : Valid f d) :
    ∃ sym, d.lib.symbols = [sym] := by
  have meta := valid.2.1.2
  cases h : d.task with
  | none =>
    rw [h] at meta
    obtain ⟨tab,_,_,eq⟩ := meta.2
    rw [← eq]
    exact ⟨GnuTables.symbol tab,rfl⟩
  | some pair =>
    obtain ⟨q,y⟩ := pair
    rw [h] at meta
    obtain ⟨sym,only,_⟩ := RelayTables.Forwarder.single meta.2
    exact ⟨sym,only⟩

/-- Equal PCs identify a unique selected target in this profile. Separate
owners have disjoint mappings and each object defines a single function. -/
theorem MappedTarget.eq_of_address {u : Target}
    (left : MappedTarget fs i t) (right : MappedTarget fs i u)
    (placed : RelayAddress.Admissible i.world.names bias)
    (same : address bias t = address bias u) : t = u := by
  rcases t with ⟨x,sym⟩
  rcases u with ⟨y,other⟩
  obtain ⟨mx,_,bx,d,f,a,_,valid,_,xmem,_⟩ := left
  obtain ⟨my,_,by',e,_,b,_,_,_,ymem,_⟩ := right
  simp only at mx my bx by' a b xmem ymem
  have eq := (RelayAddress.physical_eq placed
    (loc := (some x,sym.value)) (other := (some y,other.value))
    ⟨mx,by omega⟩ ⟨my,by omega⟩).mp same
  cases Option.some.inj (Prod.mk.inj eq).1
  cases Option.some.inj (a.symm.trans b)
  obtain ⟨_,only⟩ := one_definition valid
  rw [only] at xmem ymem
  rw [List.mem_singleton.mp xmem,List.mem_singleton.mp ymem]

theorem physical_slot_iff (input : Inputs raw fs i) (sched : ScheduleOK i.world s)
    (ready : link i.world s = .ready ps)
    (placed : RelayAddress.Admissible i.world.names bias) (w : Words)
    (req : Requests i.world r) (mem : t ∈ i.world.targets) :
    emit bias w ps (physical bias r.slot) = some (address bias t) ↔
      store ps r.slot = some t := by
  constructor
  · intro actual
    obtain ⟨u,_,hit,mapped,_,word⟩ := physical_slot input sched ready placed w req
    have same := mapped.eq_of_address (input.mapped_target mem) placed
      (Option.some.inj (word.symm.trans actual))
    exact same ▸ hit
  · exact fun hit => (physical_hit input sched ready placed w hit).2.2

/-- Read an initial word at an absolute address. Only file-backed bytes
inside the declared windows are visible. -/
def initialWords (i : Input) (bias : Biases) (a : Nat) : Option Nat := do
  if 0x400000 ≤ a ∧ a+8 ≤ 0x402000 then
    GnuImage.uint i.app a 8
  else
    let x ← i.world.names.find? (fun x => decide (bias x ≤ a ∧ a+8 ≤ bias x + 8192))
    let d ← i.find x
    GnuImage.uint d.img (a - bias x) 8

private theorem locate_dso {x : DsoLoad.Bytes} {k : Nat}
    (placed : RelayAddress.Admissible i.world.names bias)
    (name : x ∈ i.world.names) (bound : k + 8 ≤ 8192) :
    i.world.names.find? (fun y =>
      decide (bias y ≤ bias x + k ∧ bias x + k + 8 ≤ bias y + 8192)) = some x := by
  cases found : i.world.names.find? (fun y =>
      decide (bias y ≤ bias x + k ∧ bias x + k + 8 ≤ bias y + 8192)) with
  | none =>
    have missing := List.find?_eq_none.mp found x name
    exact (missing (decide_eq_true (by constructor <;> omega))).elim
  | some y =>
    have mem := List.mem_of_find?_eq_some found
    have hit := List.find?_some found
    simp only [decide_eq_true_eq] at hit
    by_cases same : x = y
    · rw [same]
    · have apart := placed.2 x name y mem same
      omega

private theorem initial_read (input : Inputs raw fs i)
    (placed : RelayAddress.Admissible i.world.names bias) (req : Requests i.world r)
    {img : Image} (source : Requester fs i r img) :
    initialWords i bias (physical bias r.slot) = GnuImage.uint img r.entry.got 8 := by
  rcases r with ⟨_|x,entry⟩
  · obtain ⟨rfl,mem⟩ := source
    obtain ⟨lo,hi⟩ := input.2.2.2.2.1 entry mem
    simp only [initialWords,Request.slot,physical,RelayAddress.base,Nat.zero_add,
      if_pos (show 0x400000 ≤ entry.got ∧ entry.got+8 ≤ 0x402000 from ⟨by omega,hi⟩)]
  · obtain ⟨d,f,q,find,_,_,rfl,_⟩ := source
    have name : x ∈ i.world.names := NeededGraph.mem_order.mpr req.1
    have start := (placed.1 x name).1
    obtain ⟨inside,aligned,_⟩ := input.request_word req
    change x ∈ i.world.names ∧ entry.got < 8192 at inside
    change entry.got % 8 = 0 at aligned
    have lookup := locate_dso placed name (k := entry.got) (by omega)
    simp only [initialWords,Request.slot,physical,RelayAddress.base,
      if_neg (show ¬ (0x400000 ≤ bias x + entry.got ∧ bias x + entry.got+8 ≤ 0x402000)
        by omega),lookup,bind,Option.bind,find,Nat.add_sub_cancel_left]

theorem Inputs.initial_bytes (input : Inputs raw fs i)
    (placed : RelayAddress.Admissible i.world.names bias) (req : Requests i.world r) :
    ∃ img bs, Requester fs i r img ∧ read img r.entry.got 8 = some bs ∧
      bs.length = 8 ∧ initialWords i bias (physical bias r.slot) = some (DsoLoad.littleEndian bs) := by
  obtain ⟨_,_,img,source,rw⟩ := input.request_word req
  have profile : ∃ file client, GnuImage.Profile file client img := by
    unfold Requester at source
    split at source
    · rw [source.1]
      exact ⟨_,_,input.1⟩
    · obtain ⟨_,_,_,_,_,valid,rfl,_⟩ := source
      exact ⟨_,_,valid.1⟩
  obtain ⟨_,_,valid⟩ := profile
  obtain ⟨seg,mem,hit,_⟩ := (GnuImage.writable_iff valid _ _).mp rw
  have bytes := (GnuImage.read_iff valid _ _ _).mpr ⟨seg,mem,hit,rfl⟩
  refine ⟨img,_,source,bytes,(GnuImage.read_bytes valid bytes).1,?_⟩
  rw [initial_read input placed req source,GnuImage.uint,bytes]
  rfl

end AbiLean.RelayFiles
