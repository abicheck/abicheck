import AbiLean.SyclWiderFamilies

open AbiLean.SyclHostSlots

def bit (value : Bool) : String := if value then "1" else "0"

def main : IO Unit := do
  for family in allFamilies do
    let states := family.states.enum
    for (index, state) in states do
      let named := states.find? fun (_, other) =>
        canonical other.spelled == canonical state.spelled
      let first := (named.map Prod.fst).getD index
      IO.println s!"state,{family.name},{index},{first},{state.layout.size},\
        {state.layout.align},{state.layout.dataSize},{bit state.layout.registers},\
        {bit state.copyable},{bit state.isClass},{bit state.tag},{cells family}"
    for (new, source) in states do
      for (old, target) in states do
        if new != old && converts source target then
          IO.println s!"converts,{family.name},{new},{old}"
  for position in Position.all do
    for sameType in [true, false] do
      for sameSize in [true, false] do
        for sameEnd in [true, false] do
          for sameReturn in [true, false] do
            for convertible in [true, false] do
              for sameTag in [true, false] do
                let (old, new) :=
                  witness sameType sameSize sameEnd sameReturn convertible sameTag
                IO.println s!"impact,{position.text},{bit sameType},{bit sameSize},\
                  {bit sameEnd},{bit sameReturn},{bit convertible},{bit sameTag},\
                  {(impact position.holding old new).text}"
  for (name, code) in transports do
    IO.println s!"transport,{name},{code}"
