import AbiLean.PackIndexing

/- Smallest set of native builds that shows every value of five option
   families and every layout they give one public record.

   A build takes one value of each family: instruction set, feature macro,
   OpenMP, code generation, linking. The product has 9720 builds. Twelve are
   necessary and enough. The bound is the largest family (twelve instruction
   set values, or the twelve layouts), not the sum and not the product.

   "Enough" has a premise: the observation splits into parts, and each part
   reads one family or the layout. `interaction_missed` shows a fault that
   breaks this premise and that the twelve builds do not find.

   Public header text, the same bytes in both releases. ALIGNED is
   alignas(64) under __AVX512F__, else alignas(32) under __AVX2__,
   else alignas(8):

     struct ALIGNED Packet {
       unsigned char lead;
       ALIGNED unsigned char lane[8];
     #ifdef WIDE_ID
       unsigned long long wide;
     #endif
     #ifdef _OPENMP
       unsigned char lock[80];
     #endif
       unsigned int tail;
     };

   The driver rules below were measured on Linux x86-64 with the Intel C++
   driver. The native half checks them on the installed one. -/
namespace AbiLean.BuildOptions

/-! ## Driver: a fold over the option tokens -/

/-- The macro gate the header sees: neither macro, __AVX2__ only, or
    __AVX512F__. -/
inductive Level where
  | l0 | l2 | l512
  deriving DecidableEq, Repr

inductive Cpu where
  | base | sse42 | avx2 | avx512
  deriving DecidableEq, Repr

def cpuLevel : Cpu → Level
  | .base | .sse42 => .l0
  | .avx2 => .l2
  | .avx512 => .l512

inductive Token where
  | march (c : Cpu)
  | x (c : Cpu)
  /-- An extra dispatched code path. The macros stay those of the base CPU. -/
  | ax (c : Cpu)
  /-- `-mavx512f` or `-mno-avx512f`. -/
  | avx512f (on : Bool)
  | defineWide
  /-- `-qopenmp` or `-qno-openmp`. -/
  | qopenmp (on : Bool)
  /-- `-fopenmp` or `-fno-openmp`. -/
  | fopenmp (on : Bool)
  /-- A code generation or linker option. No macro depends on it. -/
  | other (text : String)
  deriving DecidableEq, Repr

structure State where
  cpu : Cpu
  avx512f : Option Bool
  wide : Bool
  q : Bool
  f : Bool
  deriving DecidableEq

def start : State := ⟨.base, none, false, false, false⟩

def step (s : State) : Token → State
  | .march c | .x c => {s with cpu := c}
  | .ax _ | .other _ => s
  | .avx512f b => {s with avx512f := some b}
  | .defineWide => {s with wide := true}
  | .qopenmp b => {s with q := b}
  | .fopenmp b => {s with f := b}

def run (ts : List Token) : State := ts.foldl step start

/-- What the preprocessor passes to the header. -/
structure Key where
  level : Level
  wide : Bool
  openmp : Bool
  deriving DecidableEq

def level (s : State) : Level :=
  match s.avx512f with
  | some true => .l512
  | some false => if cpuLevel s.cpu = .l512 then .l2 else cpuLevel s.cpu
  | none => cpuLevel s.cpu

def header (ts : List Token) : Key :=
  let s := run ts
  ⟨level s, s.wide, s.q || s.f⟩

/-- A field that each token either sets or leaves alone holds the value of
    the last token that sets it. -/
theorem fold_last {σ τ β : Type} (step : σ → τ → σ) (get : σ → β)
    (pick : τ → Option β)
    (h : ∀ s t, get (step s t) = (pick t).getD (get s)) (ts : List τ) (s : σ) :
    get (ts.foldl step s) = ((ts.filterMap pick).getLast?).getD (get s) := by
  induction ts generalizing s with
  | nil => rfl
  | cons t ts ih =>
    rw [List.foldl_cons, ih, h]
    cases e : pick t with
    | none => rw [List.filterMap_cons_none e]; rfl
    | some v => rw [List.filterMap_cons_some e, List.getLast?_cons]; rfl

def pickCpu : Token → Option Cpu
  | .march c | .x c => some c
  | _ => none

def pickAvx512f : Token → Option Bool
  | .avx512f b => some b
  | _ => none

def pickQ : Token → Option Bool
  | .qopenmp b => some b
  | _ => none

def pickF : Token → Option Bool
  | .fopenmp b => some b
  | _ => none

def last {β : Type} (pick : Token → Option β) (ts : List Token) : Option β :=
  (ts.filterMap pick).getLast?

/-- For any token list, however long, only the last `-march`/`-x` sets the
    CPU. The two spellings overwrite each other. -/
theorem cpu_last (ts : List Token) : (run ts).cpu = (last pickCpu ts).getD .base :=
  fold_last step State.cpu pickCpu (by intro s t; cases t <;> rfl) ts start

theorem avx512f_last (ts : List Token) : (run ts).avx512f = last pickAvx512f ts := by
  have h := fold_last step State.avx512f (fun t => (pickAvx512f t).map some)
    (by intro s t; cases t <;> rfl) ts start
  have e : ts.filterMap (fun t => (pickAvx512f t).map some) =
      (ts.filterMap pickAvx512f).map some := (List.map_filterMap ..).symm
  rw [e, List.getLast?_map] at h
  unfold run last
  rw [h]
  cases (ts.filterMap pickAvx512f).getLast? <;> rfl

theorem q_last (ts : List Token) : (run ts).q = (last pickQ ts).getD false :=
  fold_last step State.q pickQ (by intro s t; cases t <;> rfl) ts start

theorem f_last (ts : List Token) : (run ts).f = (last pickF ts).getD false :=
  fold_last step State.f pickF (by intro s t; cases t <;> rfl) ts start

/-- The OpenMP macro is set while either switch is on. Cancelling one
    spelling leaves the other. -/
theorem openmp_independent (ts : List Token) :
    (header ts).openmp = ((last pickQ ts).getD false || (last pickF ts).getD false) := by
  show ((run ts).q || (run ts).f) = _
  rw [q_last, f_last]

/-- The level needs only the last CPU token and the last AVX-512F switch.
    Their mutual order and all earlier tokens do not matter. -/
theorem level_history (a b : List Token) (cpu : last pickCpu a = last pickCpu b)
    (switch : last pickAvx512f a = last pickAvx512f b) :
    (header a).level = (header b).level := by
  show level (run a) = level (run b)
  unfold level
  rw [cpu_last, cpu_last, avx512f_last, avx512f_last, cpu, switch]

theorem ax_changes_nothing (a b : List Token) (c : Cpu) :
    run (a ++ .ax c :: b) = run (a ++ b) := by
  simp [run, step]

/-- At most five tokens with the same effect as any longer history. -/
def shorten (ts : List Token) : List Token :=
  let s := run ts
  [.march s.cpu, .qopenmp s.q, .fopenmp s.f] ++
  (match s.avx512f with | none => [] | some b => [.avx512f b]) ++
  (if s.wide then [.defineWide] else [])

/-- Longer option histories need no extra build for the header. -/
theorem longer_histories (ts : List Token) :
    run (shorten ts) = run ts ∧ (shorten ts).length ≤ 5 := by
  unfold shorten
  generalize run ts = s
  obtain ⟨c, a, w, q, f⟩ := s
  cases a <;> cases w <;> simp [run, step, start]

/-! ## The five families -/

inductive Isa where
  | none | ax512 | xsse42 | x512_then_base
  | march_avx2 | x_avx2 | x512_no_f | march512_then_x2
  | march_512 | x_512 | mavx512f | march2_then_x512
  deriving DecidableEq, Repr

inductive Feature where
  | off | on
  deriving DecidableEq, Repr

inductive OpenMP where
  | none | q | f | q_cancelled | q_then_fno
  deriving DecidableEq, Repr

inductive Codegen where
  | none | tune | frame | fp_precise | zmm | vector_width | no_interpose
  | no_plt | unroll
  deriving DecidableEq, Repr

inductive Link where
  | none | static_stdcxx | static_gcc | static_intel | exclude_libs
  | symbolic_functions | symbolic | gc_sections | now
  deriving DecidableEq, Repr

def isas : List Isa :=
  [.none, .ax512, .xsse42, .x512_then_base,
   .march_avx2, .x_avx2, .x512_no_f, .march512_then_x2,
   .march_512, .x_512, .mavx512f, .march2_then_x512]
def features : List Feature := [.off, .on]
def openmps : List OpenMP := [.none, .q, .f, .q_cancelled, .q_then_fno]
def codegens : List Codegen :=
  [.none, .tune, .frame, .fp_precise, .zmm, .vector_width, .no_interpose,
   .no_plt, .unroll]
def links : List Link :=
  [.none, .static_stdcxx, .static_gcc, .static_intel, .exclude_libs,
   .symbolic_functions, .symbolic, .gc_sections, .now]

def Isa.tokens : Isa → List Token
  | .none => []
  | .ax512 => [.ax .avx512]
  | .xsse42 => [.x .sse42]
  | .x512_then_base => [.x .avx512, .march .base]
  | .march_avx2 => [.march .avx2]
  | .x_avx2 => [.x .avx2]
  | .x512_no_f => [.x .avx512, .avx512f false]
  | .march512_then_x2 => [.march .avx512, .x .avx2]
  | .march_512 => [.march .avx512]
  | .x_512 => [.x .avx512]
  | .mavx512f => [.avx512f true]
  | .march2_then_x512 => [.march .avx2, .x .avx512]

def Feature.tokens : Feature → List Token
  | .off => []
  | .on => [.defineWide]

def OpenMP.tokens : OpenMP → List Token
  | .none => []
  | .q => [.qopenmp true]
  | .f => [.fopenmp true]
  | .q_cancelled => [.qopenmp true, .qopenmp false]
  | .q_then_fno => [.qopenmp true, .fopenmp false]

def Codegen.tokens : Codegen → List Token
  | .none => []
  | .tune => [.other "-mtune=haswell"]
  | .frame => [.other "-fno-omit-frame-pointer"]
  | .fp_precise => [.other "-fp-model=precise"]
  | .zmm => [.other "-qopt-zmm-usage=high"]
  | .vector_width => [.other "-mprefer-vector-width=256"]
  | .no_interpose => [.other "-fno-semantic-interposition"]
  | .no_plt => [.other "-fno-plt"]
  | .unroll => [.other "-funroll-loops"]

def Link.tokens : Link → List Token
  | .none => []
  | .static_stdcxx => [.other "-static-libstdc++"]
  | .static_gcc => [.other "-static-libgcc"]
  | .static_intel => [.other "-static-intel"]
  | .exclude_libs => [.other "-Wl,--exclude-libs,ALL"]
  | .symbolic_functions => [.other "-Wl,-Bsymbolic-functions"]
  | .symbolic => [.other "-Wl,-Bsymbolic"]
  | .gc_sections => [.other "-Wl,--gc-sections"]
  | .now => [.other "-Wl,-z,now"]

structure Build where
  isa : Isa
  feature : Feature
  openmp : OpenMP
  codegen : Codegen
  link : Link
  deriving DecidableEq

def tokens (b : Build) : List Token :=
  b.isa.tokens ++ b.feature.tokens ++ b.openmp.tokens ++ b.codegen.tokens ++ b.link.tokens

/-- The three header inputs, computed from the whole command line. -/
def key (b : Build) : Key := header (tokens b)

theorem isa_levels :
    isas.map (fun i => (header i.tokens).level) =
      [.l0, .l0, .l0, .l0, .l2, .l2, .l2, .l2, .l512, .l512, .l512, .l512] := by
  decide

theorem openmp_states :
    openmps.map (fun o => (header o.tokens).openmp) =
      [false, true, true, false, true] := by decide

/-- Each header input comes from its own family. Code generation and link
    options reach none of them. -/
theorem key_split (b : Build) :
    key b = ⟨(header b.isa.tokens).level, (header b.feature.tokens).wide,
      (header b.openmp.tokens).openmp⟩ := by
  obtain ⟨i, w, o, c, l⟩ := b
  have inert : key ⟨i, w, o, c, l⟩ = header (i.tokens ++ w.tokens ++ o.tokens) := by
    unfold key header run tokens
    simp only [List.foldl_append]
    cases c <;> cases l <;> rfl
  rw [inert]
  cases i <;> cases w <;> cases o <;> rfl

/-! ## Record layout -/

structure Layout where
  size : Nat
  alignment : Nat
  laneAt : Nat
  wideAt : Option Nat
  lockAt : Option Nat
  tailAt : Nat
  deriving DecidableEq

def roundUp (n align : Nat) : Nat := (n + align - 1) / align * align

def gate : Level → Nat
  | .l0 => 8
  | .l2 => 32
  | .l512 => 64

def layout (k : Key) : Layout :=
  let a := gate k.level
  let lane := roundUp 1 a
  let wide := roundUp (lane + 8) 8
  let afterWide := if k.wide then wide + 8 else lane + 8
  let afterLock := if k.openmp then afterWide + 80 else afterWide
  let tail := roundUp afterLock 4
  ⟨roundUp (tail + 4) a, a, lane,
   if k.wide then some wide else none,
   if k.openmp then some afterWide else none, tail⟩

def layoutOf (b : Build) : Layout := layout (key b)

def keys : List Key :=
  [Level.l0, .l2, .l512].flatMap fun v =>
    [false, true].flatMap fun w => [false, true].map fun o => ⟨v, w, o⟩

theorem keys_complete (k : Key) : k ∈ keys := by
  obtain ⟨v, w, o⟩ := k
  cases v <;> cases w <;> cases o <;> decide

theorem layouts_distinct : (keys.map layout).length = 12 ∧ (keys.map layout).Nodup := by
  decide +kernel

theorem layout_injective (a b : Key) (h : layout a = layout b) : a = b := by
  have all : keys.all (fun a => keys.all fun b =>
      decide (layout a = layout b → a = b)) = true := by decide +kernel
  exact of_decide_eq_true (List.all_eq_true.mp
    (List.all_eq_true.mp all a (keys_complete a)) b (keys_complete b)) h

/-- Size and alignment alone merge layouts. The offsets are needed. -/
theorem size_is_not_enough :
    let a := layout ⟨.l2, false, false⟩
    let b := layout ⟨.l2, true, false⟩
    a.size = b.size ∧ a.alignment = b.alignment ∧ a.tailAt ≠ b.tailAt := by decide

/-! ## The product and the schedule -/

theorem isas_complete (v : Isa) : v ∈ isas := by cases v <;> decide
theorem features_complete (v : Feature) : v ∈ features := by cases v <;> decide
theorem openmps_complete (v : OpenMP) : v ∈ openmps := by cases v <;> decide
theorem codegens_complete (v : Codegen) : v ∈ codegens := by cases v <;> decide
theorem links_complete (v : Link) : v ∈ links := by cases v <;> decide

def pairs {α β : Type} (xs : List α) (ys : List β) : List (α × β) :=
  xs.flatMap fun x => ys.map fun y => (x, y)

theorem mem_pairs {α β : Type} {xs : List α} {ys : List β} {x : α} {y : β}
    (hx : x ∈ xs) (hy : y ∈ ys) : (x, y) ∈ pairs xs ys :=
  List.mem_flatMap.mpr ⟨x, hx, List.mem_map.mpr ⟨y, hy, rfl⟩⟩

theorem pairs_length {α β : Type} (xs : List α) (ys : List β) :
    (pairs xs ys).length = xs.length * ys.length := by
  induction xs with
  | nil => simp [pairs]
  | cons x xs ih =>
    have split : pairs (x :: xs) ys = ys.map (fun y => (x, y)) ++ pairs xs ys := rfl
    rw [split, List.length_append, List.length_map, ih, List.length_cons, Nat.succ_mul,
      Nat.add_comm]

theorem pairs_nodup {α β : Type} {xs : List α} {ys : List β}
    (hx : xs.Nodup) (hy : ys.Nodup) : (pairs xs ys).Nodup := by
  induction xs with
  | nil => exact List.Pairwise.nil
  | cons x xs ih =>
    obtain ⟨absent, rest⟩ := List.nodup_cons.mp hx
    have split : pairs (x :: xs) ys = ys.map (fun y => (x, y)) ++ pairs xs ys := rfl
    rw [split]
    refine List.pairwise_append.mpr ⟨?_, ih rest, ?_⟩
    · exact List.pairwise_map.mpr (hy.imp fun ne eq => ne (Prod.mk.inj eq).2)
    · intro p hp q hq eq
      obtain ⟨y, _, rfl⟩ := List.mem_map.mp hp
      obtain ⟨z, hz, hq⟩ := List.mem_flatMap.mp hq
      obtain ⟨w, _, hw⟩ := List.mem_map.mp hq
      exact absent ((Prod.mk.inj (hw.trans eq.symm)).1 ▸ hz)

def full : List Build :=
  (pairs isas (pairs features (pairs openmps (pairs codegens links)))).map
    fun (i, w, o, c, l) => ⟨i, w, o, c, l⟩

theorem full_complete (b : Build) : b ∈ full :=
  List.mem_map.mpr ⟨(b.isa, b.feature, b.openmp, b.codegen, b.link),
    mem_pairs (isas_complete _) (mem_pairs (features_complete _)
      (mem_pairs (openmps_complete _)
        (mem_pairs (codegens_complete _) (links_complete _)))), rfl⟩

/-- The product has 9720 different builds. -/
theorem full_size : full.length = 9720 ∧ full.Nodup := by
  constructor
  · simp only [full, List.length_map, pairs_length]
    rfl
  · refine List.pairwise_map.mpr ((pairs_nodup (by decide) (pairs_nodup (by decide)
      (pairs_nodup (by decide) (pairs_nodup (by decide) (by decide))))).imp ?_)
    rintro ⟨i, w, o, c, l⟩ ⟨i', w', o', c', l'⟩ ne eq
    exact ne (by cases eq; rfl)

/-- Row `i`: the instruction set values in order. OpenMP alternates, the
    feature changes every second row. -/
def row (i : Nat) : Build where
  isa := isas.getD i .none
  feature := if i / 2 % 2 = 1 then .on else .off
  openmp := if i % 2 = 0 then [.none, .q_cancelled].getD (i / 2 % 2) .none
    else [.q, .f, .q_then_fno].getD (i / 2 % 3) .none
  codegen := codegens.getD (if i < 9 then i else i - 8) .none
  link := links.getD (if i < 9 then (i + 1) % 9 else i - 5) .none

def schedule : List Build := (List.range 12).map row

structure Covers (s : List Build) : Prop where
  layouts : ∀ b, layoutOf b ∈ s.map layoutOf
  isa : ∀ v, v ∈ s.map Build.isa
  feature : ∀ v, v ∈ s.map Build.feature
  openmp : ∀ v, v ∈ s.map Build.openmp
  codegen : ∀ v, v ∈ s.map Build.codegen
  link : ∀ v, v ∈ s.map Build.link

theorem covers_of_keys (s : List Build) (h : keys ⊆ s.map key)
    (isa : isas ⊆ s.map Build.isa) (feature : features ⊆ s.map Build.feature)
    (openmp : openmps ⊆ s.map Build.openmp) (codegen : codegens ⊆ s.map Build.codegen)
    (link : links ⊆ s.map Build.link) : Covers s where
  layouts b := by
    obtain ⟨r, hr, eq⟩ := List.mem_map.mp (h (keys_complete (key b)))
    exact List.mem_map.mpr ⟨r, hr, congrArg layout eq⟩
  isa v := isa (isas_complete v)
  feature v := feature (features_complete v)
  openmp v := openmp (openmps_complete v)
  codegen v := codegen (codegens_complete v)
  link v := link (links_complete v)

theorem schedule_covers :
    schedule.length = 12 ∧ schedule.Nodup ∧ Covers schedule := by
  refine ⟨rfl, by decide +kernel, covers_of_keys _ ?_ ?_ ?_ ?_ ?_ ?_⟩ <;> decide +kernel

/-! ## Lower bounds -/

/-- A build shows one value of each projection, so a list that shows all
    required values is at least that long. Rows may repeat. -/
theorem projection_minimum {α : Type} [DecidableEq α] (project : Build → α)
    (required : List α) (distinct : required.Nodup) (s : List Build)
    (all : ∀ v ∈ required, v ∈ s.map project) : required.length ≤ s.length := by
  simpa using PackIndexing.required_length required (s.map project) distinct all

theorem keys_reached (k : Key) : ∃ b, key b = k := by
  have h : keys ⊆ schedule.map key := by decide +kernel
  obtain ⟨b, _, eq⟩ := List.mem_map.mp (h (keys_complete k))
  exact ⟨b, eq⟩

/-- First reason for twelve: the layouts. -/
theorem layout_minimum (s : List Build)
    (all : ∀ b, layoutOf b ∈ s.map layoutOf) : 12 ≤ s.length := by
  have le := projection_minimum layoutOf (keys.map layout) layouts_distinct.2 s (by
    intro v hv
    obtain ⟨k, _, rfl⟩ := List.mem_map.mp hv
    obtain ⟨b, rfl⟩ := keys_reached k
    exact all b)
  simpa [layouts_distinct.1] using le

/-- Second reason, independent of the header: the instruction set values. -/
theorem isa_minimum (s : List Build) (all : ∀ v, v ∈ s.map Build.isa) :
    12 ≤ s.length :=
  projection_minimum Build.isa isas (by decide) s fun v _ => all v

/-- The achieved bound is the largest requirement. The sum over the layouts
    and the families is 49 and the product is 9720. -/
theorem bound_is_the_maximum :
    let needs := [keys.length, isas.length, features.length, openmps.length,
      codegens.length, links.length]
    schedule.length = needs.foldl max 0 ∧ needs.sum = 49 ∧
    (∀ s, Covers s → needs.foldl max 0 ≤ s.length) ∧ Covers schedule :=
  ⟨by decide, by decide, fun s h => layout_minimum s h.layouts, schedule_covers.2.2⟩

/-! ## Faults of a checker -/

/-- An observation in five parts. The layout part reads the layout and each
    other part reads one family. The feature macro has no part of its own:
    it only reaches the header, so it acts through the layout. -/
structure Observer (α β γ δ ε : Type) where
  layout : Layout → α
  isa : Isa → β
  openmp : OpenMP → γ
  codegen : Codegen → δ
  link : Link → ε

def Observer.observe {α β γ δ ε : Type} (o : Observer α β γ δ ε) (b : Build) :
    α × β × γ × δ × ε :=
  (o.layout (layoutOf b), o.isa b.isa, o.openmp b.openmp, o.codegen b.codegen, o.link b.link)

def detects {α : Type} (base mutant : Build → α) (s : List Build) : Prop :=
  ∃ b ∈ s, base b ≠ mutant b

/-- Every covering list finds the same faults as the product. A fault may
    sit in several parts at once. -/
theorem covering_retains_faults {α β γ δ ε : Type} (s : List Build) (h : Covers s)
    (base mutant : Observer α β γ δ ε) :
    detects base.observe mutant.observe full ↔ detects base.observe mutant.observe s := by
  constructor
  · rintro ⟨b, _, ne⟩
    apply Classical.byContradiction
    intro missed
    have same : ∀ r ∈ s, base.observe r = mutant.observe r := fun r hr =>
      Classical.byContradiction fun d => missed ⟨r, hr, d⟩
    simp only [Observer.observe, Prod.mk.injEq] at same
    apply ne
    simp only [Observer.observe, Prod.mk.injEq]
    refine ⟨?_, ?_, ?_, ?_, ?_⟩
    · obtain ⟨r, hr, eq⟩ := List.mem_map.mp (h.layouts b)
      rw [← eq]; exact (same r hr).1
    · obtain ⟨r, hr, eq⟩ := List.mem_map.mp (h.isa b.isa)
      rw [← eq]; exact (same r hr).2.1
    · obtain ⟨r, hr, eq⟩ := List.mem_map.mp (h.openmp b.openmp)
      rw [← eq]; exact (same r hr).2.2.1
    · obtain ⟨r, hr, eq⟩ := List.mem_map.mp (h.codegen b.codegen)
      rw [← eq]; exact (same r hr).2.2.2.1
    · obtain ⟨r, hr, eq⟩ := List.mem_map.mp (h.link b.link)
      rw [← eq]; exact (same r hr).2.2.2.2
  · rintro ⟨b, _, ne⟩
    exact ⟨b, full_complete b, ne⟩

theorem schedule_retains_faults {α β γ δ ε : Type} (base mutant : Observer α β γ δ ε) :
    detects base.observe mutant.observe full ↔
      detects base.observe mutant.observe schedule :=
  covering_retains_faults schedule schedule_covers.2.2 base mutant

/-- A checker that is wrong on one layout only. -/
def layoutFault (at_ : Layout) : Observer Bool Unit Unit Unit Unit :=
  ⟨fun l => decide (l = at_), fun _ => (), fun _ => (), fun _ => (), fun _ => ()⟩

/-- A checker that is wrong on one instruction set value only. -/
def isaFault (at_ : Isa) : Observer Unit Bool Unit Unit Unit :=
  ⟨fun _ => (), fun i => decide (i = at_), fun _ => (), fun _ => (), fun _ => ()⟩

/-- A checker with no fault, for the comparison with the two above. -/
def quietLayout : Observer Bool Unit Unit Unit Unit :=
  ⟨fun _ => false, fun _ => (), fun _ => (), fun _ => (), fun _ => ()⟩
def quietIsa : Observer Unit Bool Unit Unit Unit :=
  ⟨fun _ => (), fun _ => false, fun _ => (), fun _ => (), fun _ => ()⟩

theorem layout_fault_minimum (s : List Build)
    (keeps : ∀ l, detects quietLayout.observe (layoutFault l).observe full →
      detects quietLayout.observe (layoutFault l).observe s) : 12 ≤ s.length := by
  apply layout_minimum s
  intro b
  obtain ⟨r, hr, ne⟩ := keeps (layoutOf b)
    ⟨b, full_complete b, by simp [Observer.observe, quietLayout, layoutFault]⟩
  exact List.mem_map.mpr ⟨r, hr, by
    simpa [Observer.observe, quietLayout, layoutFault] using ne⟩

theorem isa_fault_minimum (s : List Build)
    (keeps : ∀ v, detects quietIsa.observe (isaFault v).observe full →
      detects quietIsa.observe (isaFault v).observe s) : 12 ≤ s.length := by
  apply isa_minimum s
  intro v
  obtain ⟨r, hr, ne⟩ := keeps v
    ⟨⟨v, .off, .none, .none, .none⟩, full_complete _, by
      simp [Observer.observe, quietIsa, isaFault]⟩
  exact List.mem_map.mpr ⟨r, hr, by
    simpa [Observer.observe, quietIsa, isaFault] using ne⟩

/-! ## What the twelve builds do not show -/

/-- Wrong only when two given options meet. -/
def interaction (b : Build) : Bool := decide (b.codegen = .zmm ∧ b.link = .now)

/-- The product finds this fault and the schedule misses it. -/
theorem interaction_missed :
    detects (fun _ => false) interaction full ∧
    ¬ detects (fun _ => false) interaction schedule := by
  constructor
  · exact ⟨⟨.none, .off, .none, .zmm, .now⟩, full_complete _, by decide⟩
  · have quiet : schedule.all (fun b => !interaction b) = true := by decide +kernel
    rintro ⟨b, hb, ne⟩
    have q := List.all_eq_true.mp quiet b hb
    exact ne (by simpa using q.symm)

/-- So no pair of five-part observers differs exactly on that fault: the
    premise of `schedule_retains_faults` excludes it. -/
theorem interaction_is_not_independent {α β γ δ ε : Type}
    (base mutant : Observer α β γ δ ε) :
    ¬ ∀ b, base.observe b ≠ mutant.observe b ↔ interaction b = true := by
  intro same
  obtain ⟨b, hb, ne⟩ := (schedule_retains_faults base mutant).mp
    ⟨⟨.none, .off, .none, .zmm, .now⟩, full_complete _, (same _).mpr (by decide)⟩
  exact interaction_missed.2 ⟨b, hb, by simp [(same b).mp ne]⟩

/-- Showing every code generation option with every link option takes at
    least 81 builds. -/
theorem pairs_minimum (s : List Build)
    (all : ∀ c l, (c, l) ∈ s.map fun b => (b.codegen, b.link)) : 81 ≤ s.length := by
  have le := projection_minimum (fun b => (b.codegen, b.link)) (pairs codegens links)
    (pairs_nodup (by decide) (by decide)) s fun p _ => all p.1 p.2
  rw [pairs_length] at le
  exact le

/-! ## Both directions, and the released build -/

/-- The released library: no option of any family. -/
def released : Build := ⟨.none, .off, .none, .none, .none⟩

def built : List Build := released :: schedule

/-- Old and new operands when options are added, then when they are dropped. -/
def added (s : List Build) : List (Build × Build) := s.map fun b => (released, b)
def dropped (s : List Build) : List (Build × Build) := s.map fun b => (b, released)

/-- Twenty-four comparisons read thirteen libraries. The second direction
    swaps the operands and needs no further build. -/
theorem both_directions :
    (added schedule ++ dropped schedule).length = 24 ∧
    built.length = 13 ∧ built.Nodup ∧
    ∀ p ∈ added schedule ++ dropped schedule, p.1 ∈ built ∧ p.2 ∈ built := by
  refine ⟨by decide, by decide, by decide +kernel, ?_⟩
  intro p hp
  rcases List.mem_append.mp hp with h | h
  · obtain ⟨b, hb, rfl⟩ := List.mem_map.mp h
    exact ⟨List.mem_cons_self .., List.mem_cons_of_mem _ hb⟩
  · obtain ⟨b, hb, rfl⟩ := List.mem_map.mp h
    exact ⟨List.mem_cons_of_mem _ hb, List.mem_cons_self ..⟩

/-- One observer per direction. A fault in either direction is found by the
    same twelve builds. -/
theorem directions_retain_faults {α β γ δ ε : Type}
    (base mutant : Bool → Observer α β γ δ ε) :
    (∃ d, detects (base d).observe (mutant d).observe full) ↔
      ∃ d, detects (base d).observe (mutant d).observe schedule :=
  exists_congr fun d => schedule_retains_faults (base d) (mutant d)

/-- The same rows with the link values not rotated. Row 0 becomes the
    released build. -/
def compact : List Build :=
  (List.range 12).map fun i =>
    {row i with link := links.getD (if i < 9 then i else i - 5) .none}

/-- Coverage alone would allow the released build to be one of the twelve.
    The rotation in `schedule` spends a thirteenth build so that every row
    differs from the released build. -/
theorem released_may_be_a_row :
    compact.length = 12 ∧ compact.head? = some released ∧ Covers compact ∧
    released ∉ schedule := by
  refine ⟨rfl, by decide +kernel, covers_of_keys _ ?_ ?_ ?_ ?_ ?_ ?_, by decide +kernel⟩ <;>
    decide +kernel

end AbiLean.BuildOptions
