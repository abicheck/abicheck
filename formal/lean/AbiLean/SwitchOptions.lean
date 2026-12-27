import AbiLean.PackIndexing

/- Smallest set of builds in which each popular Linux switch can be seen.

   A switch acts in up to two places. It defines or removes macros, and the
   public record has one field for each macro below, so the header shows it. It may also
   fill slots that hold one value, as `-O1` and `-Os` do. Every other
   switch only has to be on the command line.

   Many switches fit into one build. Two need separate builds only when one
   hides the other. Thirteen builds are necessary and enough for all of them,
   although there are more than a hundred switches.

   The bound is about these gates. A header that also tests `__nehalem__` can
   show `-march=nehalem` beside `-mavx`, and needs fewer builds.

   The gates below are what the macros of GCC 13 and icpx 2026.2 show on
   x86-64. The native half measures them again. A gate is a macro state that
   the base command line does not have. -/
namespace AbiLean.SwitchOptions

inductive Gate where
  | sse3 | ssse3 | sse41 | sse42 | avx | avx2 | fma | f16c | aes | pclmul | rtm | waitpkg
  | clwb | clflushopt | avx512f | avx512cd | avx512bw | avx512dq | avx512vl | avx512vbmi |
  avx512bf16 | size | asan | tsan | unoptimized | before14 | before17 | cxx20 | openmp |
  reentrant | freestanding | noexcept | nortti | ndebug | fortify | assertions
  deriving DecidableEq, Repr

/-- One switch: its text, the build that shows it, the slots it fills and the fields it adds. -/
structure Switch where
  text : String
  row : Nat
  slots : List String
  gates : List Gate
  deriving DecidableEq, Repr

def table : List Switch :=
  [
   ⟨"-msse", 0, [], []⟩,
   ⟨"-msse2", 1, [], []⟩,
   ⟨"-msse3", 0, [], [.sse3]⟩,
   ⟨"-mssse3", 1, [], [.sse3, .ssse3]⟩,
   ⟨"-msse4.1", 2, [], [.sse3, .ssse3, .sse41]⟩,
   ⟨"-msse4.2", 3, [], [.sse3, .ssse3, .sse41, .sse42]⟩,
   ⟨"-msse4", 4, [], [.sse3, .ssse3, .sse41, .sse42]⟩,
   ⟨"-march=nehalem", 5, ["march"], [.sse3, .ssse3, .sse41, .sse42]⟩,
   ⟨"-march=corei7", 6, ["march"], [.sse3, .ssse3, .sse41, .sse42]⟩,
   ⟨"-mavx", 7, [], [.sse3, .ssse3, .sse41, .sse42, .avx]⟩,
   ⟨"-mavx2", 8, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2]⟩,
   ⟨"-mavx512f", 9, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f]⟩,
   ⟨"-mavx512bw", 10, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f, .avx512bw]⟩,
   ⟨"-mavx512vbmi", 11, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f, .avx512bw, .avx512vbmi]⟩,
   ⟨"-march=icelake-server", 12, ["march"], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f, .avx512cd, .avx512bw, .avx512dq, .avx512vl, .aes, .pclmul, .clwb, .clflushopt, .avx512vbmi]⟩,
   ⟨"-march=haswell", 9, ["march"], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .pclmul]⟩,
   ⟨"-march=skylake-avx512", 11, ["march"], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f, .avx512cd, .avx512bw, .avx512dq, .avx512vl, .aes, .pclmul, .clwb, .clflushopt]⟩,
   ⟨"-mavx512cd", 10, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f, .avx512cd]⟩,
   ⟨"-mavx512dq", 10, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f, .avx512dq]⟩,
   ⟨"-mavx512vl", 10, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f, .avx512vl]⟩,
   ⟨"-mavx512bf16", 11, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .avx2, .fma, .f16c, .avx512f, .avx512bw, .avx512bf16]⟩,
   ⟨"-mfma", 8, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .fma]⟩,
   ⟨"-mf16c", 8, [], [.sse3, .ssse3, .sse41, .sse42, .avx, .f16c]⟩,
   ⟨"-maes", 0, [], [.aes]⟩,
   ⟨"-mpclmul", 1, [], [.pclmul]⟩,
   ⟨"-mrtm", 2, [], [.rtm]⟩,
   ⟨"-mwaitpkg", 3, [], [.waitpkg]⟩,
   ⟨"-mclwb", 4, [], [.clwb]⟩,
   ⟨"-mclflushopt", 5, [], [.clflushopt]⟩,
   ⟨"-O0", 0, ["level"], [.unoptimized]⟩,
   ⟨"-O", 1, ["level"], []⟩,
   ⟨"-O1", 2, ["level"], []⟩,
   ⟨"-O3", 3, ["level"], []⟩,
   ⟨"-Os", 4, ["level"], [.size]⟩,
   ⟨"-Og", 5, ["level"], []⟩,
   ⟨"-Oz", 6, ["level"], [.size]⟩,
   ⟨"-std=c++11", 1, ["standard"], [.before14, .before17]⟩,
   ⟨"-std=c++14", 2, ["standard"], [.before17]⟩,
   ⟨"-std=c++20", 3, ["standard"], [.cxx20]⟩,
   ⟨"-std=c++0x", 4, ["standard"], [.before14, .before17]⟩,
   ⟨"-fsanitize=address", 7, ["shadow"], [.asan]⟩,
   ⟨"-fsanitize=thread", 8, ["shadow", "leaks"], [.tsan]⟩,
   ⟨"-fsanitize=undefined", 9, ["ubsan"], []⟩,
   ⟨"-fsanitize=leak", 10, ["leaks"], []⟩,
   ⟨"-fsanitize=memory", 11, ["shadow", "leaks"], []⟩,
   ⟨"-fsanitize=address,undefined", 12, ["shadow", "ubsan"], [.asan]⟩,
   ⟨"-fsanitize=fuzzer-no-link", 6, [], []⟩,
   ⟨"-fsanitize-memory-track-origins", 11, [], []⟩,
   ⟨"-fno-sanitize-recover=all", 9, [], []⟩,
   ⟨"-static-libasan", 7, [], []⟩,
   ⟨"-static-libsan", 9, ["libsan"], []⟩,
   ⟨"-shared-libasan", 12, ["libsan"], []⟩,
   ⟨"-flto", 0, ["lto"], []⟩,
   ⟨"-flto=thin", 1, ["lto"], []⟩,
   ⟨"-flto=full", 2, ["lto"], []⟩,
   ⟨"-flto=auto", 3, ["lto"], []⟩,
   ⟨"-ffat-lto-objects", 0, [], []⟩,
   ⟨"-fprofile-arcs", 4, [], []⟩,
   ⟨"-ftest-coverage", 4, [], []⟩,
   ⟨"-fprofile-instr-generate", 5, [], []⟩,
   ⟨"-fcoverage-mapping", 5, [], []⟩,
   ⟨"-fwrapv", 0, ["overflow"], []⟩,
   ⟨"-ftrapv", 1, ["overflow"], []⟩,
   ⟨"-fno-strict-overflow", 2, ["overflow"], []⟩,
   ⟨"-fstack-protector", 0, ["canary"], []⟩,
   ⟨"-fstack-protector-strong", 1, ["canary"], []⟩,
   ⟨"-fstack-protector-all", 2, ["canary"], []⟩,
   ⟨"-fcf-protection", 3, ["cet"], []⟩,
   ⟨"-fcf-protection=full", 4, ["cet"], []⟩,
   ⟨"-fopenmp", 7, ["openmp"], [.openmp, .reentrant]⟩,
   ⟨"-fiopenmp", 8, ["openmp"], [.openmp]⟩,
   ⟨"-fopenmp-simd", 9, [], []⟩,
   ⟨"-qopenmp-simd", 10, [], []⟩,
   ⟨"-fopenmp-version=51", 7, [], []⟩,
   ⟨"-fvisibility=hidden", 11, [], []⟩,
   ⟨"-fvisibility-inlines-hidden", 12, [], []⟩,
   ⟨"-fno-exceptions", 5, ["exceptions"], [.noexcept]⟩,
   ⟨"-fexceptions", 6, ["exceptions"], []⟩,
   ⟨"-fno-rtti", 6, ["rtti"], [.nortti]⟩,
   ⟨"-frtti", 5, ["rtti"], []⟩,
   ⟨"-D_GLIBCXX_ASSERTIONS", 7, [], [.assertions]⟩,
   ⟨"-D_GLIBCXX_USE_CXX11_ABI=0", 8, [], []⟩,
   ⟨"-DNDEBUG", 9, [], [.ndebug]⟩,
   ⟨"-D_FORTIFY_SOURCE=2", 1, ["fortify"], [.fortify]⟩,
   ⟨"-D_FORTIFY_SOURCE=3", 2, ["fortify"], [.fortify]⟩,
   ⟨"-pthread", 10, [], [.reentrant]⟩,
   ⟨"-ffreestanding", 5, [], [.freestanding]⟩,
   ⟨"-fsized-deallocation", 7, [], []⟩,
   ⟨"-fno-short-enums", 8, [], []⟩,
   ⟨"-fomit-frame-pointer", 0, ["frame"], []⟩,
   ⟨"-fno-omit-frame-pointer", 1, ["frame"], []⟩,
   ⟨"-mno-omit-leaf-frame-pointer", 2, [], []⟩,
   ⟨"-mindirect-branch-register", 3, [], []⟩,
   ⟨"-mtune=generic", 0, [], []⟩,
   ⟨"-mprefer-vector-width=512", 12, [], []⟩,
   ⟨"-falign-stack=maintain-16-byte", 3, [], []⟩,
   ⟨"-ffp-model=precise", 4, [], []⟩,
   ⟨"-ffp-contract=off", 5, [], []⟩,
   ⟨"-fno-builtin", 6, [], []⟩,
   ⟨"-fno-unwind-tables", 7, [], []⟩,
   ⟨"-fno-asynchronous-unwind-tables", 7, [], []⟩,
   ⟨"-fstack-clash-protection", 8, [], []⟩,
   ⟨"-fno-strict-aliasing", 8, [], []⟩,
   ⟨"-ffunction-sections", 9, [], []⟩,
   ⟨"-fdata-sections", 9, [], []⟩,
   ⟨"-fno-delete-null-pointer-checks", 10, [], []⟩,
   ⟨"-funswitch-loops", 10, [], []⟩,
   ⟨"-finline-functions", 11, [], []⟩,
   ⟨"-finline-limit=100", 11, [], []⟩,
   ⟨"-fno-optimize-sibling-calls", 11, [], []⟩,
   ⟨"-fcheck-new", 12, [], []⟩,
   ⟨"-fno-common", 12, [], []⟩,
   ⟨"-fno-plt", 6, [], []⟩,
   ⟨"-fno-zero-initialized-in-bss", 10, [], []⟩,
   ⟨"-fno-use-cxa-atexit", 6, [], []⟩,
   ⟨"-funroll-loops", 12, [], []⟩]

abbrev Build := List Switch

/-- The gates of a build are those of all its switches. -/
def fields (b : Build) : List Gate := b.flatMap Switch.gates

def SameSlot (a b : Switch) : Prop := ∃ x ∈ a.slots, x ∈ b.slots

instance (a b : Switch) : Decidable (SameSlot a b) :=
  inferInstanceAs (Decidable (∃ x ∈ a.slots, _))

/-- Another switch in the build takes a slot that this one fills. -/
def replaced (b : Build) (s : Switch) : Prop := ∃ o ∈ b, o ≠ s ∧ SameSlot o s

instance (b : Build) (s : Switch) : Decidable (replaced b s) :=
  inferInstanceAs (Decidable (∃ o ∈ b, _))

/-- The build shows the switch: it is there, its slots are its own, and if it
    has gates, at least one of them comes from no other switch. -/
def Shows (b : Build) (s : Switch) : Prop :=
  s ∈ b ∧ ¬ replaced b s ∧
    (s.gates = [] ∨ ∃ g ∈ s.gates, ∀ o ∈ b, o ≠ s → g ∉ o.gates)

instance (b : Build) (s : Switch) : Decidable (Shows b s) :=
  inferInstanceAs (Decidable (_ ∧ _ ∧ _))

def ShowsAll (builds : List Build) : Prop := ∀ s ∈ table, ∃ b ∈ builds, Shows b s

/-! ## Enough -/

def build (r : Nat) : Build := table.filter fun s => s.row = r

def schedule : List Build := (List.range 13).map build

theorem table_nodup : (table.map Switch.text).Nodup := by decide +kernel

theorem schedule_shows : schedule.length = 13 ∧ ShowsAll schedule := by
  refine ⟨rfl, ?_⟩
  have all : ∀ s ∈ table, s.row < 13 ∧ Shows (build s.row) s := by decide +kernel
  intro s hs
  obtain ⟨lt, shown⟩ := all s hs
  exact ⟨build s.row, List.mem_map.mpr ⟨s.row, List.mem_range.mpr lt, rfl⟩, shown⟩

/-! ## Necessary -/

/-- One of the two hides the other in any build that has both. -/
def Hides (a b : Switch) : Prop :=
  SameSlot a b ∨ (a.gates ≠ [] ∧ ∀ g ∈ a.gates, g ∈ b.gates) ∨
    (b.gates ≠ [] ∧ ∀ g ∈ b.gates, g ∈ a.gates)

instance (a b : Switch) : Decidable (Hides a b) :=
  inferInstanceAs (Decidable (_ ∨ _ ∨ _))

theorem not_both {a c : Switch} (ne : a ≠ c) (hides : Hides a c) (b : Build)
    (ha : Shows b a) (hc : Shows b c) : False := by
  obtain ⟨ina, slota, gatea⟩ := ha
  obtain ⟨inc, _, gatec⟩ := hc
  rcases hides with ⟨x, xa, xc⟩ | ⟨some_, sub⟩ | ⟨some_, sub⟩
  · exact slota ⟨c, inc, ne.symm, x, xc, xa⟩
  · rcases gatea with none_ | ⟨g, hg, own⟩
    · exact some_ none_
    · exact own c inc ne.symm (sub g hg)
  · rcases gatec with none_ | ⟨g, hg, own⟩
    · exact some_ none_
    · exact own a ina ne (sub g hg)

def chainNames : List String :=
  [
   "-msse3", "-mssse3", "-msse4.1", "-msse4.2", "-msse4", "-march=nehalem",
   "-march=corei7", "-mavx", "-mavx2", "-mavx512f", "-mavx512bw", "-mavx512vbmi",
   "-march=icelake-server"]

/-- The thirteen switches of the bound: the instruction set levels, the two
    names of the same level, and three processors. -/
def chain : List Switch := table.filter fun s => s.text ∈ chainNames

theorem chain_hides :
    chain.length = 13 ∧ chain.Nodup ∧ ∀ a ∈ chain, ∀ c ∈ chain, a ≠ c → Hides a c := by
  decide +kernel

/-- Any list of builds that shows a set of switches which hide one another
    has at least one build for each of them. -/
theorem needs_one_each (switches : List Switch) (distinct : switches.Nodup)
    (hides : ∀ a ∈ switches, ∀ c ∈ switches, a ≠ c → Hides a c)
    (builds : List Build) (all : ∀ s ∈ switches, ∃ b ∈ builds, Shows b s) :
    switches.length ≤ builds.length := by
  let shown (b : Build) : Option Switch := switches.find? fun s => Shows b s
  have found : ∀ s ∈ switches.map some, s ∈ builds.map shown := by
    intro x hx
    obtain ⟨s, hs, rfl⟩ := List.mem_map.mp hx
    obtain ⟨b, hb, sees⟩ := all s hs
    refine List.mem_map.mpr ⟨b, hb, ?_⟩
    show switches.find? (fun s => Shows b s) = some s
    cases e : switches.find? (fun s => Shows b s) with
    | none => exact absurd (List.find?_eq_none.mp e s hs) (by simpa using sees)
    | some t =>
      have ht := List.mem_of_find?_eq_some e
      have st : Shows b t := by simpa using List.find?_some e
      by_cases eq : t = s
      · rw [eq]
      · exact (not_both eq (hides t ht s hs eq) b st sees).elim
  have distinct' : (switches.map some).Nodup :=
    List.pairwise_map.mpr (distinct.imp fun ne eq => ne (Option.some.inj eq))
  simpa using PackIndexing.required_length _ _ distinct' found

/-- Thirteen is the minimum. -/
theorem minimum :
    (∀ builds, ShowsAll builds → 13 ≤ builds.length) ∧
      schedule.length = 13 ∧ ShowsAll schedule := by
  refine ⟨fun builds all => ?_, schedule_shows⟩
  have le := needs_one_each chain chain_hides.2.1 chain_hides.2.2 builds
    fun s hs => all s (List.mem_filter.mp hs).1
  rwa [chain_hides.1] at le

/-! ## What the builds find -/

/-- A checker that loses the switches in `lost`: it neither lists them nor
    passes their macros to the header parse. -/
def seen (lost : List Switch) (b : Build) : Build := b.filter fun s => s ∉ lost

/-- The header parse has the fields of the real build. -/
def SameFields (a b : List Gate) : Prop := ∀ g, g ∈ a ↔ g ∈ b

/-- Losing the macros of any set of switches changes the fields of a build
    that shows one of them. No second fault can cover it up. -/
theorem lost_macros_found (lost : List Switch) (s : Switch) (inLost : s ∈ lost)
    (gated : s.gates ≠ []) (b : Build) (shown : Shows b s) :
    ¬ SameFields (fields (seen lost b)) (fields b) := by
  obtain ⟨ins, _, none_ | ⟨g, hg, own⟩⟩ := shown
  · exact absurd none_ gated
  · intro same
    obtain ⟨o, ho, hgo⟩ := List.mem_flatMap.mp
      ((same g).mpr (List.mem_flatMap.mpr ⟨s, ins, hg⟩))
    obtain ⟨ob, kept⟩ := List.mem_filter.mp ho
    by_cases eq : o = s
    · exact absurd inLost (by simpa [eq] using kept)
    · exact own o ob eq hgo

/-- So the thirteen builds find every such fault in the table. -/
theorem schedule_finds (lost : List Switch) (s : Switch) (known : s ∈ table)
    (inLost : s ∈ lost) (gated : s.gates ≠ []) :
    ∃ b ∈ schedule, ¬ SameFields (fields (seen lost b)) (fields b) := by
  obtain ⟨b, hb, shown⟩ := schedule_shows.2 s known
  exact ⟨b, hb, lost_macros_found lost s inLost gated b shown⟩

/-- One build with every switch is not enough: a checker that drops `-mavx`
    gives the right fields for it. -/
theorem one_build_misses :
    ∃ s ∈ table, s.gates ≠ [] ∧
      SameFields (fields (seen [s] table)) (fields table) := by
  have h : ∃ s ∈ table, s.gates ≠ [] ∧
      (∀ g ∈ fields (seen [s] table), g ∈ fields table) ∧
      (∀ g ∈ fields table, g ∈ fields (seen [s] table)) := by decide +kernel
  obtain ⟨s, hs, gated, one, two⟩ := h
  exact ⟨s, hs, gated, fun g => ⟨one g, two g⟩⟩

/-- A fault that needs two switches at once is outside the claim: no build
    has both `-mavx` and `-Os`. -/
theorem pairs_are_not_covered :
    ∃ a ∈ table, ∃ c ∈ table, ¬ Hides a c ∧ ∀ b ∈ schedule, ¬ (a ∈ b ∧ c ∈ b) := by
  decide +kernel

def Gate.name : Gate → String := fun g => ((reprStr g).splitOn ".").getLast!

def csv : List String :=
  "row,option,slot,fields" :: table.map fun s =>
    s!"{s.row},\"{s.text}\",{" ".intercalate s.slots},{" ".intercalate (s.gates.map Gate.name)}"

end AbiLean.SwitchOptions
