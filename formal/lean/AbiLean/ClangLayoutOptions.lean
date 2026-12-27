import AbiLean.PackIndexing

namespace AbiLean.ClangLayoutOptions

/-- Projection for the Linux x86-64 C11/C++17 layout fixture. The refusal
    key preserves the exit code and absence of artifacts. -/
abbrev Key := Option (Bool × Bool × Nat × Bool × Bool)

def built (cxx optimized : Bool) (cap : Nat) (shortEnum shortWchar : Bool) : Key :=
  some (cxx, optimized, cap, shortEnum, shortWchar)

private def widths := [(false, false), (false, true), (true, false), (true, true)]
private def caps := [1, 2, 3, 4, 8, 16]

def basis : List Key :=
  none :: [false, true].flatMap fun cxx =>
    (caps.flatMap fun cap => widths.map fun (e, w) => built cxx true cap e w) ++
    (caps.map fun cap => built cxx false cap false false) ++
    [built cxx false 16 true false, built cxx false 16 false true] ++
    ((widths.drop 1).map fun (e, w) => built cxx false 2 e w)

set_option maxHeartbeats 2000000 in
theorem unique : basis.Nodup := by decide +kernel

theorem size : basis.length = 71 := by decide

/-- Transfer from a representative to other profiles requires equality of
    the native artifact and L2 observations for equal keys. -/
theorem preserves {K Profile Observation : Type} (key : Profile → K)
    (observe : Profile → Observation) (profiles : List Profile)
    (covered : ∀ p, key p ∈ profiles.map key)
    (agrees : ∀ p q, key p = key q → observe p = observe q) (p : Profile) :
    observe p ∈ profiles.map observe := by
  obtain ⟨q, hq, same⟩ := List.mem_map.mp (covered p)
  exact List.mem_map.mpr ⟨q, hq, agrees q p same⟩

theorem achieved {Profile Observation : Type} (key : Profile → Key)
    (observe : Profile → Observation) (profiles : List Profile)
    (inDomain : ∀ p, key p ∈ basis)
    (onePerKey : (profiles.map key).Perm basis)
    (agrees : ∀ p q, key p = key q → observe p = observe q) :
    profiles.length = 71 ∧ ∀ p, observe p ∈ profiles.map observe := by
  constructor
  · simpa only [List.length_map, size] using onePerKey.length_eq
  · exact preserves key observe profiles
      (fun p => onePerKey.mem_iff.mpr (inDomain p)) agrees

/-- If every key occurs, and native observations distinguish keys,
    any schedule preserving the observations needs at least 71 profiles. -/
theorem minimum {Profile Observation : Type} (key : Profile → Key)
    (observe : Profile → Observation) (profiles : List Profile)
    (realized : ∀ k ∈ basis, ∃ p, key p = k)
    (separates : ∀ p q, observe p = observe q → key p = key q)
    (covered : ∀ p, observe p ∈ profiles.map observe) :
    71 ≤ profiles.length := by
  have subset : basis ⊆ profiles.map key := by
    intro k hk
    obtain ⟨p, rfl⟩ := realized k hk
    obtain ⟨q, hq, same⟩ := List.mem_map.mp (covered p)
    exact List.mem_map.mpr ⟨q, hq, separates q p same⟩
  simpa only [size, List.length_map] using
    PackIndexing.required_length _ _ unique subset

/-- An unused-switch line carries the spelling (true for the positive
    switch), and promotion changes its text. An invalid numeric spelling
    adds a final error line (true for `invalid`, false for `-1`). -/
abbrev DiagnosticKey := Key × Fin 5 × Bool × Option Bool

private def unusedOrder (order : Fin 5) : List Bool :=
  #[[], [true], [false], [true, false], [false, true]][order.val]'order.isLt

/-- A promoted unused-switch error stops the driver before it can
    diagnose the invalid numeric spelling. -/
def diagnosticKey (artifact : Key) (order : Fin 5) (werror : Bool)
    (invalid : Option Bool) : DiagnosticKey :=
  let promoted := order != 0 && werror
  (artifact, order, promoted, if promoted then none else invalid)

theorem invalid_hidden_by_promotion (order : Fin 5) (used : order ≠ 0)
    (invalid : Bool) :
    diagnosticKey none order true (some invalid) = diagnosticKey none order true none := by
  simp [diagnosticKey, bne_iff_ne, used]

def diagnosticBasis : List DiagnosticKey :=
  ((basis.drop 1).flatMap fun key =>
    let orders := if key.any (fun (_, opt, _, e, w) => opt && !e && !w)
      then List.finRange 5 else [0]
    orders.map fun order => diagnosticKey key order false none) ++
  ((List.finRange 5).flatMap fun order =>
    [false, true].map fun invalid => diagnosticKey none order false (some invalid)) ++
  [diagnosticKey none 1 true none, diagnosticKey none 2 true none]

set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
set_option synthInstance.maxSize 256 in
theorem diagnostic_unique : diagnosticBasis.Nodup := by decide +kernel

set_option maxRecDepth 8192 in
theorem diagnostic_size : diagnosticBasis.length = 130 := by decide

set_option maxRecDepth 8192 in
theorem diagnostic_breakdown :
    (diagnosticBasis.filter fun (artifact, order, _, _) => artifact.isSome && order == 0).length = 70 ∧
    (diagnosticBasis.filter fun (artifact, order, _, _) => artifact.isSome && order != 0).length = 48 ∧
    (diagnosticBasis.filter fun (artifact, _, _, _) => artifact.isNone).length = 12 := by
  decide


private def packing (positive : Bool) : String :=
  if positive then "-fpack-struct" else "-fno-pack-struct"

private def numeric (value : String) : String := "-fpack-struct=" ++ value

private def ordered (pack : String) (unused : List Bool) : List String :=
  unused.take 1 |>.map packing |>.append (pack :: (unused.drop 1).map packing)

/-- Construct a driver command for each modeled class. The Python bridge
    checks these commands against the declared native profile domain. -/
def diagnosticFlags : DiagnosticKey → List String
  | (none, order, promoted, invalid) =>
    let unused := unusedOrder order
    let pack := numeric (invalid.elim "2" fun word => if word then "invalid" else "-1")
    ["-std=c11", "-O2"] ++
      (if promoted && unused == [false] then [pack, packing false] else ordered pack unused) ++
      (if promoted then ["-Werror"] else [])
  | (some (cxx, opt, cap, e, w), order, _, _) =>
    let unused := unusedOrder order
    let widths := (if e then ["-fshort-enums"] else []) ++
      (if w then ["-fshort-wchar"] else [])
    let options :=
      if opt && !unused.isEmpty then ordered (numeric (toString cap)) unused
      else if (e || w) && cap != 16 then
        [numeric (toString cap), if e then "-fshort-enums" else "-fno-short-enums",
          if w then "-fshort-wchar" else "-fno-short-wchar"]
      else if cap == 16 then widths
      else [numeric (toString cap)]
    [if cxx then "-std=c++17" else "-std=c11", if opt then "-O2" else "-O0"] ++ options

def diagnosticProfiles := diagnosticBasis.map diagnosticFlags

theorem diagnostic_profile_count : diagnosticProfiles.length = 130 := by
  simp only [diagnosticProfiles, List.length_map, diagnostic_size]

theorem diagnostic_achieved {Profile Observation : Type}
    (key : Profile → DiagnosticKey) (observe : Profile → Observation)
    (profiles : List Profile) (inDomain : ∀ p, key p ∈ diagnosticBasis)
    (onePerKey : (profiles.map key).Perm diagnosticBasis)
    (agrees : ∀ p q, key p = key q → observe p = observe q) :
    profiles.length = 130 ∧ ∀ p, observe p ∈ profiles.map observe := by
  constructor
  · simpa only [List.length_map, diagnostic_size] using onePerKey.length_eq
  · exact preserves key observe profiles
      (fun p => onePerKey.mem_iff.mpr (inDomain p)) agrees

set_option synthInstance.maxSize 256 in
theorem diagnostic_minimum {Profile Observation : Type}
    (key : Profile → DiagnosticKey) (observe : Profile → Observation) (profiles : List Profile)
    (realized : ∀ k ∈ diagnosticBasis, ∃ p, key p = k)
    (separates : ∀ p q, observe p = observe q → key p = key q)
    (covered : ∀ p, observe p ∈ profiles.map observe) :
    130 ≤ profiles.length := by
  have subset : diagnosticBasis ⊆ profiles.map key := by
    intro k hk
    obtain ⟨p, rfl⟩ := realized k hk
    obtain ⟨q, hq, same⟩ := List.mem_map.mp (covered p)
    exact List.mem_map.mpr ⟨q, hq, separates q p same⟩
  simpa only [diagnostic_size, List.length_map] using
    PackIndexing.required_length _ _ diagnostic_unique subset

end AbiLean.ClangLayoutOptions
