Distinguish dependent `std::void_t` specializations that test equality,
inequality, member calls, subscripts, or a call-operator address in a
`decltype` operand. A predicate change that removes the original
specialization now reaches the API comparison.
