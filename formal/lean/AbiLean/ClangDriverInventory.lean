import AbiLean.PackIndexing

namespace AbiLean.ClangDriverInventory

inductive Disposition where
  | linked | driverLimit | linkLimit
  deriving DecidableEq, BEq

/-- The fixed review queue from Debian Clang 19.1.7 on Linux x86-64.
    These expectations are checked against independently validated native receipts. -/
private def linked : List String :=
  ["--target=<value>",
   "-D",
   "-I",
   "-U",
   "-Wl,<arg>",
   "-Xlinker",
   "-Xpreprocessor",
   "-faligned-allocation",
   "-fapple-pragma-pack",
   "-fc++-abi=<value>",
   "-fchar8_t",
   "-fclang-abi-compat=<version>",
   "-fcommon",
   "-fcxx-exceptions",
   "-fdeclspec",
   "-fdefine-target-os-macros",
   "-fdwarf-exceptions",
   "-femulated-tls",
   "-fexceptions",
   "-fexperimental-relative-c++-abi-vtables",
   "-fgnu89-inline",
   "-fgnuc-version=<value>",
   "-fignore-exceptions",
   "-flto",
   "-flto=<value>",
   "-flto=auto",
   "-flto=jobserver",
   "-fms-compatibility",
   "-fms-compatibility-version=<value>",
   "-fms-extensions",
   "-fmsc-version=<value>",
   "-fno-char8_t",
   "-fno-common",
   "-fno-declspec",
   "-fno-define-target-os-macros",
   "-fno-exceptions",
   "-fno-experimental-relative-c++-abi-vtables",
   "-fno-lto",
   "-fno-plt",
   "-fno-rtti",
   "-fno-short-wchar",
   "-fno-signed-char",
   "-fno-split-stack",
   "-fno-use-cxa-atexit",
   "-fno-visibility-inlines-hidden-static-local-var",
   "-fpack-struct=<value>",
   "-fpcc-struct-return",
   "-frandomize-layout-seed-file=<file>",
   "-frandomize-layout-seed=<seed>",
   "-freg-struct-return",
   "-fseh-exceptions",
   "-fshort-enums",
   "-fshort-wchar",
   "-fsigned-char",
   "-fsized-deallocation",
   "-fsplit-stack",
   "-fstrict-flex-arrays=<n>",
   "-fvirtual-function-elimination",
   "-fvisibility-global-new-delete-hidden",
   "-fvisibility-global-new-delete=<value>",
   "-fvisibility-inlines-hidden",
   "-fvisibility-inlines-hidden-static-local-var",
   "-fvisibility-ms-compat",
   "-fvisibility=<value>",
   "-imacros",
   "-include",
   "-iquote",
   "-isystem",
   "-malign-double",
   "-march=<value>",
   "-mlong-double-128",
   "-mlong-double-64",
   "-mlong-double-80",
   "-mms-bitfields",
   "-mno-ms-bitfields",
   "-mrtd",
   "-mstack-alignment=<value>",
   "-mstackrealign",
   "-mtune=<value>",
   "-nostdinc++",
   "-pthread",
   "-std=<value>",
   "-stdlib++-isystem",
   "-stdlib=<value>",
   "-x"]

private def driverLimits : List String :=
  ["-fasync-exceptions",
   "-fno-rtti-data",
   "-fxl-pragma-pack",
   "-mcpu=<value>",
   "-regcall4"]

private def linkLimits : List String :=
  ["-fsjlj-exceptions"]

def rows : List (String × Disposition) :=
  (linked.map (·, .linked)) ++
    (driverLimits.map (·, .driverLimit)) ++ (linkLimits.map (·, .linkLimit))

set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
theorem unique_spellings : (rows.map Prod.fst).Nodup := by decide +kernel

theorem counts :
    rows.length = 91 ∧ linked.length = 85 ∧ driverLimits.length = 5 ∧ linkLimits.length = 1 := by
  decide

/-- A schedule that accounts for every spelling needs at least one record
    for each. This counts records, since one native build can cover several. -/
theorem minimum_records (records : List String)
    (covered : rows.map Prod.fst ⊆ records) : 91 ≤ records.length := by
  simpa only [List.length_map, counts.1] using
    PackIndexing.required_length _ _ unique_spellings covered

end AbiLean.ClangDriverInventory
