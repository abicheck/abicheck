/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderCheck
import AbiLean.HeaderPrint

/-! Domain exclusions are not successful or failing migrations. -/
namespace AbiLean.HeaderControls
open HeaderRaw HeaderPrint HeaderCheck

set_option maxRecDepth 12000
set_option maxHeartbeats 6000000

def excluded : List String :=
  ["", "#define LOCAL", "#define LOCAL\n  ", "#define LOCAL\n#define LOCAL\n",
   "#define LOCAL \\\nint x;\n", "/* comment */\n#define LOCAL\n",
   "static const int x = 1; #define LOCAL\n",
   "static const int x = 1;\n#define LOCAL\nint y;\n",
   "static const int class = 1;\n#define LOCAL\n",
   "static const int x = 07;\n#define LOCAL\n",
   "static const int x = 2147483648;\n#define LOCAL\n",
   "static const int x = {1};\n#define LOCAL\n",
   "static const struct T x = {1};\n#define LOCAL\n",
   "struct T { int x; int x; };\n#define LOCAL\n",
   "struct T { struct T x; };\n#define LOCAL\n",
   "struct T { int x; int y; };\nstatic const struct T t = {1};\n#define LOCAL\n"]

theorem outside : ∀ s ∈ excluded, (elaborate (bytes s)).isNone = true := by decide +kernel

def old := bytes "struct T { int x; };\nstatic const struct T t = {1};\n#define LOCAL\n"
def new := bytes "struct T { int y; };\nstatic const struct T t = {1};\n#define LOCAL\n"
def client := bytes "#include \"config.h\"\nint main(void) { LOCAL return t.x; }\n"

theorem direction :
    inspect ⟨client,old,new⟩ = some ⟨1,none,some ⟨1,.missingField⟩⟩ ∧
    inspect ⟨client,new,old⟩ = none ∧
    inspect ⟨client,old,[]⟩ = none ∧
    inspect ⟨client ++ [0],old,new⟩ = none := by decide +kernel

#print axioms outside
#print axioms direction
end AbiLean.HeaderControls
