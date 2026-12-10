"""Declaration, class, namespace and template witnesses."""

from .single_factor_edits import HeaderEdit

HEADERS = (
    HeaderEdit(
        "remove-second-base",
        "base-specifier-list",
        "struct A{}; struct B{}; struct D:A,B{};",
        "struct A{}; struct B{}; struct D:A{};",
        "B* use(D* p){return p;}",
    ),
    HeaderEdit(
        "class-default-access",
        "class-key",
        "struct S { int field; };",
        "class S { int field; };",
        "int use(S s){return s.field;}",
    ),
    HeaderEdit(
        "narrow-enum-base",
        "enum-base",
        "enum E:unsigned int { item };",
        "enum E:unsigned char { item };",
        'static_assert(sizeof(E)==sizeof(unsigned int),"enum width");',
    ),
    HeaderEdit(
        "scope-enumerators",
        "enum-key",
        "enum E { item };",
        "enum class E { item };",
        "E use(){return item;}",
    ),
    HeaderEdit(
        "rename-enumerator",
        "enumerator",
        "enum E { first };",
        "enum E { initial };",
        "E use(){return first;}",
    ),
    HeaderEdit(
        "remove-enumerator",
        "enumerator-list",
        "enum E { first, last };",
        "enum E { first };",
        "E use(){return last;}",
    ),
    HeaderEdit(
        "make-method-pure",
        "pure-specifier",
        "struct S { virtual int run(); };",
        "struct S { virtual int run()=0; };",
        "S instance;",
    ),
    HeaderEdit(
        "retarget-namespace-alias",
        "namespace-alias-definition",
        "namespace A { struct X {}; } namespace B {} namespace api=A;",
        "namespace A { struct X {}; } namespace B {} namespace api=B;",
        "api::X instance;",
    ),
    HeaderEdit(
        "remove-using-directive",
        "using-directive",
        "namespace api { struct X {}; } using namespace api;",
        "namespace api { struct X {}; }",
        "X instance;",
    ),
    HeaderEdit(
        "change-trailing-reference",
        "trailing-return-type",
        "auto get() -> int&;",
        "auto get() -> int;",
        "void use(){get()=1;}",
    ),
    HeaderEdit(
        "rename-qualified-typedef",
        "typedef-name",
        "struct S { typedef int Value; };",
        "struct S { typedef int Result; };",
        "int* use(S::Value* p){return p;}",
    ),
    HeaderEdit(
        "static-to-instance",
        "storage-class-specifier",
        "struct S { static int value; };",
        "struct S { int value; };",
        "int* use(){return &S::value;}",
    ),
)


HEADERS += (
    HeaderEdit(
        "dynamic-throw-contract",
        "dynamic-exception-specification",
        "void f() throw();",
        "void f() throw(int);",
        'static_assert(noexcept(f()), "nonthrowing API");',
        through=2014,
    ),
    HeaderEdit(
        "override-exception-list",
        "type-id-list",
        "struct B { virtual void f() throw(int,long); };",
        "struct B { virtual void f() throw(int); };",
        "struct D:B { void f() throw(long) override; };",
        through=2014,
    ),
    HeaderEdit(
        "exception-spec-equivalent",
        "exception-specification",
        "void f() throw();",
        "void f() noexcept;",
        'static_assert(noexcept(f()), "nonthrowing API");',
        True,
        through=2014,
    ),
    HeaderEdit(
        "conditional-noexcept",
        "noexcept-specification",
        "void f() noexcept(true);",
        "void f() noexcept(false);",
        'static_assert(noexcept(f()), "nonthrowing API");',
        through=2014,
    ),
    HeaderEdit(
        "replace-base-type",
        "base-type-specifier",
        "struct A{}; struct B{}; struct D:A{};",
        "struct A{}; struct B{}; struct D:B{};",
        "A* use(D* p){return p;}",
        through=2014,
    ),
    HeaderEdit(
        "move-namespace-extension",
        "extension-namespace-definition",
        "namespace A{} namespace B{} namespace A{struct X{};}",
        "namespace A{} namespace B{} namespace B{struct X{};}",
        "A::X x;",
        through=2014,
    ),
    HeaderEdit(
        "rename-original-namespace",
        "original-namespace-definition",
        "namespace api{struct X{};}",
        "namespace api2{struct X{};}",
        "api::X x;",
        through=2014,
    ),
    HeaderEdit(
        "lookup-original-namespace",
        "original-namespace-name",
        "namespace A{struct X{};} namespace B{} using namespace A;",
        "namespace A{struct X{};} namespace B{} using namespace B;",
        "X x;",
        through=2014,
    ),
    HeaderEdit(
        "change-floating-value",
        "floating-literal",
        "constexpr double value=1.25;",
        "constexpr double value=1.5;",
        'static_assert(value==1.25,"value");',
        through=2017,
    ),
    HeaderEdit(
        "change-floating-suffix",
        "floating-suffix",
        "constexpr auto value=1.0f;",
        "constexpr auto value=1.0L;",
        "const float* use(){return &value;}",
        through=2017,
    ),
)


HEADERS += (
    HeaderEdit(
        "loop-initializer-scope",
        "for-init-statement",
        "#define REPEAT for(int i=0;i<2;++i)",
        "#define REPEAT for(int j=0;j<2;++j)",
        "int use(){int n=0; REPEAT { n+=i; } return n;}",
        through=2014,
    ),
    HeaderEdit(
        "trailing-base-type",
        "trailing-type-specifier",
        "auto get() -> int;",
        "auto get() -> long;",
        "int (*p)()=get;",
        through=2014,
    ),
    HeaderEdit(
        "trailing-type-qualifiers",
        "trailing-type-specifier-seq",
        "auto get() -> int*;",
        "auto get() -> const int*;",
        "int* use(){return get();}",
        through=2014,
    ),
    HeaderEdit(
        "literal-floating-overload",
        "user-defined-floating-literal",
        'constexpr int operator"" _a(long double){return 1;} constexpr int operator"" _b(long double){return 2;} constexpr int value=1.0_a;',
        'constexpr int operator"" _a(long double){return 1;} constexpr int operator"" _b(long double){return 2;} constexpr int value=1.0_b;',
        'static_assert(value==1,"literal operator");',
        through=2017,
    ),
    HeaderEdit(
        "pseudo-destructor-alias",
        "pseudo-destructor-name",
        "#define END(p) (p)->~T()",
        "#define END(p) (p)->~U()",
        "using T=int; using U=double; void use(T* p){END(p);}",
        through=2017,
    ),
)


HEADERS += (
    HeaderEdit(
        "remove-template-prefix",
        "template-declaration",
        "template<class T> struct S {};",
        "struct S {};",
        "S<int> item;",
    ),
    HeaderEdit(
        "specialize-other-argument",
        "explicit-specialization",
        "template<class> struct S {}; template<> struct S<int>{using T=int;};",
        "template<class> struct S {}; template<> struct S<long>{using T=int;};",
        "S<int>::T item;",
    ),
    HeaderEdit(
        "explicit-enum-argument",
        "explicit-specialization",
        "namespace ns { enum class Tag { red, blue }; } "
        "inline constexpr unsigned long Max = static_cast<unsigned long>(-1); "
        "template<ns::Tag T, unsigned long N> struct S; "
        "template<> struct S<ns::Tag::red, Max> { int keep; int removed; }; "
        "template<> struct S<ns::Tag::blue, Max> { int keep; int removed; };",
        "namespace ns { enum class Tag { red, blue }; } "
        "inline constexpr unsigned long Max = static_cast<unsigned long>(-1); "
        "template<ns::Tag T, unsigned long N> struct S; "
        "template<> struct S<static_cast<ns::Tag>(0), static_cast<unsigned long>(-1)> { int keep; }; "
        "template<> struct S<ns::Tag::blue, Max> { int keep; int removed; };",
        "int use(S<ns::Tag::red, Max> value) { return value.removed; }",
    ),
    HeaderEdit(
        "explicit-dependent-enum-value",
        "explicit-specialization",
        "namespace ns { enum class Tag { first }; enum class Other { first }; } "
        "template<class T, T Value> struct S; "
        "template<> struct S<ns::Tag, ns::Tag::first> { int keep; int removed; }; "
        "template<> struct S<ns::Other, ns::Other::first> { int keep; int removed; };",
        "namespace ns { enum class Tag { first }; enum class Other { first }; } "
        "template<class E, E Key> struct S; "
        "using Alias = ns::Tag; "
        "template<> struct S<Alias, static_cast<Alias>(0)> { int keep; }; "
        "template<> struct S<ns::Other, ns::Other::first> { int keep; int removed; };",
        "int use(S<ns::Tag, ns::Tag::first> value) { return value.removed; }",
    ),
    HeaderEdit(
        "explicit-macro-inline-enum",
        "explicit-specialization",
        "namespace ns { inline namespace v1 { enum class Tag { first, second }; } }\n"
        "template<ns::Tag A> struct S;\n"
        "#define TRAIT(Name, Field) template<> struct S<ns::Tag::Name> { int keep; Field };\n"
        "TRAIT(first, int removed;)\nTRAIT(second, int removed;)\n#undef TRAIT\n",
        "namespace ns { inline namespace v1 { enum class Tag { first, second }; } }\n"
        "template<ns::Tag A> struct S;\n"
        "#define TRAIT(Name, Field) template<> struct S<ns::Tag::Name> { int keep; Field };\n"
        "TRAIT(first, )\nTRAIT(second, int removed;)\n#undef TRAIT\n",
        "int use(S<ns::Tag::first> value) { return value.removed; }",
    ),
    HeaderEdit(
        "explicit-enum-layout-growth",
        "explicit-specialization",
        "namespace ns { enum class Tag { first }; enum class Other { first }; } "
        "template<class T, T Value> struct S; "
        "template<> struct S<ns::Tag, ns::Tag::first> {}; "
        "template<> struct S<ns::Other, ns::Other::first> { char unchanged; }; "
        "using Octet = signed char; template<class> struct Native; "
        "template<> struct Native<Octet> { Octet byte; };",
        "namespace ns { enum class Tag { first }; enum class Other { first }; } "
        "template<class T, T Value> struct S; "
        "template<> struct S<ns::Tag, ns::Tag::first> { unsigned payload; }; "
        "template<> struct S<ns::Other, ns::Other::first> { char unchanged; }; "
        "using Octet = signed char; template<class> struct Native; "
        "template<> struct Native<Octet> { Octet byte; };",
        'static_assert(sizeof(S<ns::Tag, ns::Tag::first>) == 1, "published size");',
    ),
    HeaderEdit(
        "explicit-bool-argument",
        "explicit-specialization",
        "template<bool B> struct S; "
        "template<> struct S<true> { int keep; int removed; }; "
        "template<> struct S<false> { int keep; int removed; };",
        "template<bool B> struct S; "
        "template<> struct S<(1 != 0)> { int keep; }; "
        "template<> struct S<false> { int keep; int removed; };",
        "int use(S<true> value) { return value.removed; }",
    ),
    HeaderEdit(
        "explicit-type-pack",
        "explicit-specialization",
        "template<class... Ts> struct S; "
        "template<> struct S<int, char> { int keep; int removed; }; "
        "template<> struct S<> { int keep; int removed; }; "
        "template<> struct S<char, int> { int keep; int removed; };",
        "template<class... Ts> struct S; "
        "using Int = int; template<> struct S<Int, char> { int keep; }; "
        "template<> struct S<> { int keep; int removed; }; "
        "template<> struct S<char, int> { int keep; int removed; };",
        "int use(S<int, char> value) { return value.removed; }",
    ),
    HeaderEdit(
        "remove-enum-import-from-explicit-specialization",
        "using-enum-declaration",
        "enum class Mode { active, idle }; struct Base {}; "
        "namespace api { inline namespace v1 { template<class> struct Renderer; "
        "template<> struct Renderer<Mode> : Base { using enum Mode; }; }}",
        "enum class Mode { active, idle }; struct Base {}; "
        "namespace api { inline namespace v1 { template<class> struct Renderer; "
        "template<> struct Renderer<Mode> : Base { using Mode::idle; }; }}",
        "static_assert(api::Renderer<Mode>::active == Mode::active);",
        since=2020,
    ),
    HeaderEdit(
        "preserve-inherited-enum-import-in-explicit-specialization",
        "using-enum-declaration",
        "enum class Mode { active, idle }; struct Base { using Mode::active; }; "
        "namespace api { inline namespace v1 { template<class> struct Renderer; "
        "template<> struct Renderer<Mode> : Base { using enum Mode; }; }}",
        "enum class Mode { active, idle }; struct Base { using Mode::active; }; "
        "namespace api { inline namespace v1 { template<class> struct Renderer; "
        "template<> struct Renderer<Mode> : Base { using Mode::idle; }; }}",
        "static_assert(api::Renderer<Mode>::active == Mode::active);",
        since=2020,
        compatible=True,
    ),
    HeaderEdit(
        "instantiate-in-header",
        "explicit-instantiation",
        "template<class> struct S {}; extern template struct S<int>;",
        "template<class> struct S {}; template struct S<int>;",
        "template struct S<int>;",
    ),
    HeaderEdit(
        "rename-class-template",
        "template-name",
        "template<class> struct Box {};",
        "template<class> struct Holder {};",
        "Box<int> item;",
    ),
    HeaderEdit(
        "retarget-specialized-type",
        "template-id",
        "template<class> struct S {}; using Item=S<int>;",
        "template<class> struct S {}; using Item=S<long>;",
        "S<int>* use(Item* p){return p;}",
    ),
    HeaderEdit(
        "require-second-template-argument",
        "template-parameter-list",
        "template<class A> struct S {};",
        "template<class A,class B> struct S {};",
        "S<int> item;",
    ),
    HeaderEdit(
        "drop-default-type",
        "type-parameter",
        "template<class T=int> struct S {};",
        "template<class T> struct S {};",
        "S<> item;",
    ),
    HeaderEdit(
        "dependent-member-type",
        "typename-specifier",
        "template<class T> using Value=typename T::value_type;",
        "template<class T> using Value=typename T::element_type;",
        "struct S{using value_type=int;}; Value<S> item;",
    ),
    HeaderEdit(
        "change-pack-pointer-depth",
        "abstract-pack-declarator",
        "template<class... T> void f(T*...);",
        "template<class... T> void f(T**...);",
        "void use(int* p,long* q){f(p,q);}",
    ),
    HeaderEdit(
        "remove-unnamed-pack",
        "noptr-abstract-pack-declarator",
        "template<class... T> void f(T...);",
        "template<class... T> void f(int);",
        "void use(){f<int,long>(1,2L);}",
    ),
    HeaderEdit(
        "lambda-return-type",
        "lambda-expression",
        "#define API [](){return 1;}",
        "#define API [](){return 1L;}",
        "int (*callback)()=API;",
    ),
    HeaderEdit(
        "lambda-add-parameter",
        "lambda-declarator",
        "#define API [](int x){return x;}",
        "#define API [](int x,int y){return x+y;}",
        "int use(){return API(2);}",
    ),
    HeaderEdit(
        "lambda-capture-default",
        "capture-default",
        "#define API(body) [&](){body;}",
        "#define API(body) [=](){body;}",
        "void use(){int x=0; API(++x)();}",
    ),
    HeaderEdit(
        "lambda-capture-reference",
        "capture",
        "#define API(body) [&x](){body;}",
        "#define API(body) [x](){body;}",
        "void use(){int x=0; API(++x)();}",
    ),
    HeaderEdit(
        "lambda-drop-capture",
        "capture-list",
        "#define API(body) [x,y](){return body;}",
        "#define API(body) [x](){return body;}",
        "int use(int x,int y){return API(x+y)();}",
    ),
    HeaderEdit(
        "lambda-reorder-capture",
        "lambda-capture",
        "#define API [x,&y](){return x+(++y);}",
        "#define API [&y,x](){return x+(++y);}",
        "int use(int x,int y){return API();}",
        True,
    ),
    HeaderEdit(
        "lambda-callback-conversion",
        "lambda-introducer",
        "#define API [](){return 1;}",
        "#define API [x](){return 1;}",
        "void use(int x){int (*p)()=API; (void)p;}",
    ),
)


HEADERS += (
    HeaderEdit(
        "remove-base-clause",
        "base-clause",
        "struct B{}; struct D:B{};",
        "struct B{}; struct D{};",
        "B* use(D* p){return p;}",
    ),
    HeaderEdit(
        "finalize-class-head",
        "class-head",
        "struct S{};",
        "struct S final{};",
        "struct D:S{};",
    ),
    HeaderEdit(
        "rename-nested-class-definition",
        "class-head-name",
        "struct S{struct A; struct B;}; struct S::A{};",
        "struct S{struct A; struct B;}; struct S::B{};",
        "S::A item;",
    ),
    HeaderEdit(
        "change-injected-class-name",
        "class-name",
        "struct B{}; struct S {using Self=S;};",
        "struct B{}; struct S {using Self=B;};",
        "S* use(S::Self* p){return p;}",
    ),
    HeaderEdit(
        "base-from-decltype",
        "class-or-decltype",
        "struct A{}; struct B{}; struct D:decltype(A{}){};",
        "struct A{}; struct B{}; struct D:decltype(B{}){};",
        "A* use(D* p){return p;}",
    ),
    HeaderEdit(
        "change-conversion-pointer-depth",
        "conversion-declarator",
        "struct S {operator int*();};",
        "struct S {operator int**();};",
        "int* use(S s){return s;}",
    ),
    HeaderEdit(
        "name-conversion-function",
        "conversion-function-id",
        "struct S {operator int();};",
        "struct S {operator long();};",
        "int use(S s){return s.operator int();}",
    ),
    HeaderEdit(
        "qualify-conversion-target",
        "conversion-type-id",
        "struct S {operator int&();};",
        "struct S {operator const int&();};",
        "int& use(S s){return s;}",
    ),
    HeaderEdit(
        "qualify-member-function",
        "cv-qualifier-seq",
        "struct S {void f() const volatile;};",
        "struct S {void f() const;};",
        "void use(const volatile S& s){s.f();}",
    ),
    HeaderEdit(
        "hide-ordinary-type-name",
        "elaborated-type-specifier",
        "struct S{}; void S(); using T=struct S;",
        "struct S{}; void S(); using T=struct U;",
        "T item;",
    ),
    HeaderEdit(
        "enum-head-qualifier",
        "enum-head",
        "enum class E:int{tag};",
        "enum class F:int{tag};",
        "E use(){return E::tag;}",
    ),
    HeaderEdit(
        "retarget-enum-name",
        "enum-name",
        "enum E{e}; enum F{f}; using T=E;",
        "enum E{e}; enum F{f}; using T=F;",
        "T item=e;",
    ),
    HeaderEdit(
        "opaque-enum-width",
        "opaque-enum-declaration",
        "enum E:unsigned char;",
        "enum E:unsigned long;",
        'static_assert(sizeof(E)==1,"width");',
    ),
    HeaderEdit(
        "remove-member-declaration",
        "member-declaration",
        "struct S{void reset();};",
        "struct S{};",
        "void use(S& s){s.reset();}",
    ),
    HeaderEdit(
        "make-member-bitfield",
        "member-declarator",
        "struct S{unsigned count;};",
        "struct S{unsigned count:3;};",
        "unsigned S::* p=&S::count;",
    ),
    HeaderEdit(
        "shorten-member-declarator-list",
        "member-declarator-list",
        "struct S{int x,y;};",
        "struct S{int x;};",
        "int S::* p=&S::y;",
    ),
    HeaderEdit(
        "reorder-access-sections",
        "member-specification",
        "class S{private: int x; public: int y;};",
        "class S{public: int x; private: int y;};",
        "int S::* p=&S::y;",
    ),
    HeaderEdit(
        "extend-virtual-specifiers",
        "virt-specifier-seq",
        "struct B{virtual void f();}; struct S:B{void f() override;};",
        "struct B{virtual void f();}; struct S:B{void f() override final;};",
        "struct D:S{void f() override;};",
    ),
    HeaderEdit(
        "change-call-parameter-clause",
        "parameter-declaration-clause",
        "int call(int,...);",
        "int call(int);",
        "int use(){return call(1,2);}",
    ),
    HeaderEdit(
        "add-call-parameter",
        "parameter-declaration-list",
        "int call(int);",
        "int call(int,int);",
        "int use(){return call(1);}",
    ),
    HeaderEdit(
        "change-array-type-alias",
        "noptr-abstract-declarator",
        "using A=int[3];",
        "using A=int[4];",
        "int (*use(A* p))[3]{return p;}",
    ),
    HeaderEdit(
        "qualify-pointer-type-alias",
        "ptr-abstract-declarator",
        "using P=int*;",
        "using P=const int*;",
        "void use(P p){*p=0;}",
    ),
    HeaderEdit(
        "change-function-type-alias",
        "abstract-declarator",
        "using F=int(double);",
        "using F=int(int);",
        "int target(double); F* p=target;",
    ),
    HeaderEdit(
        "preserve-declaration-specifier-order",
        "decl-specifier-seq",
        "extern const int n;",
        "const extern int n;",
        "const int* p=&n;",
        True,
    ),
    HeaderEdit(
        "change-declared-pointer-depth",
        "ptr-declarator",
        "extern int* p;",
        "extern int** p;",
        "int* use(){return p;}",
    ),
    HeaderEdit(
        "rename-exported-declarator",
        "declarator-id",
        "extern int count;",
        "extern int size;",
        "int* p=&count;",
    ),
    HeaderEdit(
        "change-array-declarator",
        "declarator",
        "extern int data[2];",
        "extern int data[3];",
        'static_assert(sizeof(data)==2*sizeof(int),"bound");',
    ),
)


HEADERS += (
    HeaderEdit(
        "replace-public-declaration",
        "declaration",
        "struct Tag{};",
        "enum class Tag{};",
        "struct Child:Tag{};",
    ),
    HeaderEdit(
        "translation-unit-redeclaration",
        "translation-unit",
        "extern int count;",
        "extern long count;",
        "int count=0;",
    ),
    HeaderEdit(
        "object-becomes-function",
        "simple-declaration",
        "extern int value;",
        "int value();",
        "int* p=&value;",
    ),
    HeaderEdit(
        "retarget-type-name",
        "type-name",
        "struct S{}; using T=S;",
        "struct S{}; using T=int;",
        "S* use(T* p){return p;}",
    ),
    HeaderEdit(
        "change-declared-type",
        "type-specifier",
        "extern int value;",
        "extern double value;",
        "int* p=&value;",
    ),
    HeaderEdit(
        "qualify-declared-type",
        "type-specifier-seq",
        "extern unsigned long value;",
        "extern const unsigned long value;",
        "void use(){++value;}",
    ),
    HeaderEdit(
        "change-language-linkage",
        "linkage-specification",
        'extern "C" int f();',
        'extern "C++" int f();',
        'extern "C" int f();',
    ),
    HeaderEdit(
        "rename-namespace-definition",
        "named-namespace-definition",
        "namespace api{int f();}",
        "namespace impl{int f();}",
        "int use(){return api::f();}",
    ),
    HeaderEdit(
        "rename-namespace-alias",
        "namespace-alias",
        "namespace impl{} namespace api=impl;",
        "namespace impl{} namespace other=impl;",
        "namespace client=api;",
    ),
    HeaderEdit(
        "remove-namespace-member",
        "namespace-body",
        "namespace api{struct X{};}",
        "namespace api{}",
        "api::X item;",
    ),
    HeaderEdit(
        "change-namespace-import",
        "namespace-name",
        "namespace A{struct X{};} namespace B{} namespace api=A;",
        "namespace A{struct X{};} namespace B{} namespace api=B;",
        "api::X item;",
    ),
    HeaderEdit(
        "change-qualified-namespace",
        "qualified-namespace-specifier",
        "namespace A{namespace N{struct X{};}} namespace B{namespace N{}} namespace api=A::N;",
        "namespace A{namespace N{struct X{};}} namespace B{namespace N{}} namespace api=B::N;",
        "api::X item;",
    ),
    HeaderEdit(
        "name-anonymous-namespace",
        "unnamed-namespace-definition",
        "namespace {struct Local{};}",
        "namespace detail{struct Local{};}",
        "Local item;",
    ),
)
