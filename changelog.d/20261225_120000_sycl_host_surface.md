### Fixed

- **A parameter that spells one template specialization in another way is no
  longer a break.** `sycl::buffer<float> &` and `sycl::buffer<float, 1> &`, or
  `sycl::float4` and `sycl::vec<float, 4>`, are one type with one mangled name.
  abicheck reported `func_params_changed`, `template_param_type_changed` and
  `mandatory_template_param_added` for them.
- **A result, field or variable that changes from one C++ enumeration to
  another of the same size is an API break.** It was a risk, although client
  code no longer compiles without a cast. The same holds for a change between an
  enumeration and an integer that C++ does not convert. An interface that C
  clients can use keeps the risk, because C converts the two.
- **A dependency's template that the headers start or stop instantiating is not
  a change of that template.** With CastXML, a first by-value use of
  `sycl::item<1>` reported its fields, bases and constructors as added, and the
  last use reported them as removed. A dependency's template that the headers no
  longer use with its fewest arguments also reported
  `mandatory_template_param_added`. A template whose definition the headers
  lose is still reported.
- **A class with a pointer in a template argument is not a pointer.** An alias
  of `std::iterator_traits<T *>` read as an opaque handle, and a change of it
  reported `handle_type_changed`.
