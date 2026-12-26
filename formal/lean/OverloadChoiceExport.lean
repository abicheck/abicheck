import AbiLean.ApiBasis.Function

/-!
Prints `formal/fixtures/overload_choice.csv`: which of two overloads a call
chooses, by the rules of `AbiLean/ApiBasis/Function.lean`. The last column has
one digit for each call: 1 or 2 for the overload, 0 where the call is
ill-formed. `tests/test_api_basis_overload_choice.py` compiles the same calls.
-/
open AbiLean.ApiBasis

private def r : Ty := .named "R"

def parameters : List (String × Ty) := [
  ("bool", .bool), ("char", .char), ("int", .int), ("long", .long), ("double", .double),
  ("int &", .ref .int), ("const int &", .ref (.const .int)),
  ("int &&", .rref .int), ("const int &&", .rref (.const .int)),
  ("const long &", .ref (.const .long)), ("long &&", .rref .long),
  ("const double &", .ref (.const .double)),
  ("int *", .ptr .int), ("const int *", .ptr (.const .int)), ("const char *", .ptr (.const .char)),
  ("R", r), ("R &", .ref r), ("const R &", .ref (.const r)), ("R &&", .rref r)]

/-- A value and an object of each type. -/
def arguments : List Arg :=
  [.bool, .char, .int, .long, .double, .ptr .int, .ptr (.const .int), r, .const r].flatMap fun ty =>
    [{ ty }, { ty, lvalue := true }]

def qualifiers : List (String × (Fn → Fn)) := [
  ("", id), ("const", ({ · with constQual := true })),
  ("&", ({ · with refQual := .lvalue })), ("&&", ({ · with refQual := .rvalue })),
  ("const &", ({ · with constQual := true, refQual := .lvalue })),
  ("const &&", ({ · with constQual := true, refQual := .rvalue })),
  ("static", ({ · with member := false }))]

/-- An object, `const` or not, named or temporary, with an `int` or a `long`. -/
def memberCalls : List (Object × Arg) :=
  [false, true].flatMap fun isConst => [true, false].flatMap fun lvalue =>
    [.int, .long].map fun ty => ({ isConst, lvalue }, { ty })

def digit (fs : List Fn) (args : List Arg) (o : Option Object) : String :=
  toString ((evaluate fs (.call ["R"] "f" args o)).getD 0)

def main : IO Unit := do
  IO.println "kind,first,second,choices"
  for (a, s) in parameters do for (b, t) in parameters do for template in [false, true] do
    if a ≠ b then
      let fs : List Fn := [
        { scope := ["R"], name := "f", params := [s], value := 1 },
        { scope := ["R"], name := "f", params := [t], value := 2, isTemplate := template }]
      let kind := if template then "template" else "function"
      IO.println s!"{kind},{a},{b},{String.join (arguments.map fun x => digit fs [x] none)}"
  for (a, s) in qualifiers do for (b, t) in qualifiers do
    let fs : List Fn := [
      s { scope := ["R"], name := "f", params := [.int], member := true, value := 1 },
      t { scope := ["R"], name := "f", params := [.long], member := true, value := 2 }]
    IO.println s!"member,{a},{b},{String.join (memberCalls.map fun (o, x) => digit fs [x] (some o))}"
