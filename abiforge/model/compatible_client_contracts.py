"""Compatible header transformations witnessed by an unchanged C or C++ client."""

from .client_contracts import ClientContract, c, cpp


def c_fields(name: str, before: str, after: str, client: str) -> ClientContract:
    def record(fields: str) -> str:
        return f"typedef struct Api {{ {fields} }} Api;"

    return c(name, record(before), record(after), client)


def cpp_members(name: str, before: str, after: str, client: str) -> ClientContract:
    def record(members: str) -> str:
        return f"struct Api {{ {members} }};"

    return cpp(name, record(before), record(after), client)


CASES = (
    c_fields(
        "signed_int_spelling",
        "signed value;",
        "int value;",
        "int *f(Api *p){return &p->value;}",
    ),
    c_fields(
        "pointee_const_position",
        "const int *p;",
        "int const *p;",
        "const int *f(Api a){return a.p;}",
    ),
    c_fields(
        "array_constant_expression",
        "int a[6];",
        "int a[2*3];",
        '_Static_assert(sizeof(((Api*)0)->a)==6*sizeof(int),"extent");',
    ),
    c_fields(
        "bitfield_width_expression",
        "unsigned f:3;",
        "unsigned f:(1+2);",
        "Api a={.f=7};",
    ),
    c_fields(
        "split_field_declarations",
        "int x,y;",
        "int x; int y;",
        '_Static_assert(offsetof(Api,y)==sizeof(int),"offset");',
    ),
    c_fields(
        "redundant_declarator_parentheses",
        "int *p;",
        "int *(p);",
        "int **f(Api *a){return &a->p;}",
    ),
    c_fields(
        "callback_parameter_names",
        "void (*cb)(int);",
        "void (*cb)(int event);",
        "void f(Api a){a.cb(1);}",
    ),
    c_fields(
        "callback_array_adjustment",
        "void (*cb)(int a[]);",
        "void (*cb)(int *a);",
        "void f(Api a,int *p){a.cb(p);}",
    ),
    c_fields(
        "callback_function_adjustment",
        "void (*cb)(int fn(void));",
        "void (*cb)(int (*fn)(void));",
        "void f(Api a,int (*fn)(void)){a.cb(fn);}",
    ),
    c_fields(
        "compatible_alignment_expression",
        "_Alignas(8) int data;",
        "_Alignas(2*4) int data;",
        '_Static_assert(_Alignof(Api)==8,"alignment");',
    ),
    c(
        "opaque_tag_forward_declaration",
        "typedef struct Impl *Api;",
        "struct Impl; typedef struct Impl *Api;",
        "struct Impl *f(Api a){return a;}",
    ),
    c(
        "enum_implicit_successor",
        "typedef enum Api { A=4,B } Api;",
        "typedef enum Api { A=4,B=5 } Api;",
        '_Static_assert(B==5,"wire id");',
    ),
    c(
        "union_alternative_order",
        "typedef union Api {int i; float f; char c;} Api;",
        "typedef union Api {int i; char c; float f;} Api;",
        "Api v={.f=1.5f}; Api w={1};",
    ),
    c(
        "array_typedef_bound",
        "typedef char Api[8];",
        "typedef char Api[1U<<3];",
        '_Static_assert(sizeof(Api)==8,"extent");',
    ),
    c(
        "pointer_typedef_qualifiers",
        "typedef int *const Api;",
        "typedef int *Handle; typedef const Handle Api;",
        "void f(Api a){*a=1;}",
    ),
    cpp_members(
        "struct_access_explicit", "int x;", "public: int x;", "int Api::*p=&Api::x;"
    ),
    cpp_members(
        "trailing_return_type",
        "virtual int f();",
        "virtual auto f()->int;",
        "struct D:Api{int f() override;};",
    ),
    cpp_members(
        "default_value_expression",
        "void put(int x=4);",
        "void put(int x=(2+2));",
        "void f(Api a){a.put();}",
    ),
    cpp_members(
        "type_alias_syntax",
        "typedef int value_type;",
        "using value_type=int;",
        "Api::value_type x=1;",
    ),
    cpp_members(
        "static_assert_added",
        "int x;",
        "int x; static_assert(sizeof(int)>=2);",
        "int f(Api a){return a.x;}",
    ),
    cpp_members(
        "friend_declaration_added",
        "int x;",
        "int x; friend struct Inspector;",
        "Api a{1};",
    ),
    cpp_members(
        "method_parameter_top_const",
        "void f(int);",
        "void f(const int);",
        "void (Api::*p)(int)=&Api::f;",
    ),
    cpp_members(
        "empty_parameter_list",
        "int f();",
        "int f(void);",
        "int f(Api a){return a.f();}",
    ),
    cpp_members(
        "noexcept_true_expression",
        "void f() noexcept;",
        "void f() noexcept(true);",
        "extern Api &api; static_assert(noexcept(api.f()));",
    ),
    cpp_members(
        "nonvirtual_method_added", "int a;", "int a; void reset() { a=0; }", "Api v{1};"
    ),
    cpp(
        "base_default_public",
        "struct B{int x;}; struct Api:B{};",
        "struct B{int x;}; struct Api:public B{};",
        "B &f(Api &a){return a;}",
    ),
    cpp(
        "enum_fixed_base_spelling",
        "enum class Api:unsigned {v};",
        "enum class Api:unsigned int {v};",
        "static_assert(sizeof(Api)==sizeof(unsigned));",
    ),
    cpp(
        "namespace_reopening",
        "namespace n{struct T{int x;}; using A=T;} using Api=n::A;",
        "namespace n{struct T{int x;};} namespace n{using A=T;} using Api=n::A;",
        "int f(Api a){return a.x;}",
    ),
    cpp(
        "template_parameter_keyword",
        "template<class T> struct Box{T x;}; using Api=Box<int>;",
        "template<typename T> struct Box{T x;}; using Api=Box<int>;",
        "int f(Api a){return a.x;}",
    ),
    cpp(
        "enum_member_appended",
        "enum class Api {tag};",
        "enum class Api {tag, next};",
        "static_assert(static_cast<int>(Api::tag)==0);",
    ),
)
