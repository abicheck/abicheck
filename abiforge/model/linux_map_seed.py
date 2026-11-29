"""C++ declarations and frozen clients for six Linux L2 map obligations."""

# Each role contains its public declaration and provider definition.
ROLES = {
    "map.gate": ("", ""),
    "map.pressure": (
        """struct Words { long a, b; };
struct Reals { double a, b; };
#define GP long, long, long, long, long
#define FP double, double, double, double, double, double, double
long gp4(long, long, long, long, Words, long);
long gp5(GP, Words, long);
long gp6(GP, long, Words, long);
double fp6(double, double, double, double, double, double, Reals, double);
double fp7(FP, Reals, double);
double fp8(FP, double, Reals, double);""",
        """long gp4(long, long, long, long, Words w, long tail) { return w.a + 10*w.b + 100*tail; }
long gp5(GP, Words w, long tail) { return w.a + 10*w.b + 100*tail; }
long gp6(GP, long, Words w, long tail) { return w.a + 10*w.b + 100*tail; }
double fp6(double, double, double, double, double, double, Reals w, double tail) { return w.a + 10*w.b + 100*tail; }
double fp7(FP, Reals w, double tail) { return w.a + 10*w.b + 100*tail; }
double fp8(FP, double, Reals w, double tail) { return w.a + 10*w.b + 100*tail; }""",
    ),
    "map.data": (
        "struct Record { int left, right; };\nRecord* record();\nint Record::*member();",
        "Record* record() { static Record r; r.left=3; r.right=7; return &r; }\n"
        "int Record::*member() { return &Record::left; }",
    ),
    "map.method": (
        "struct Methods { virtual int first(); virtual int second(); };\nMethods* methods();",
        "int Methods::first() { return 3; }\nint Methods::second() { return 7; }\n"
        "Methods* methods() { static Methods m; return &m; }",
    ),
    "map.array": (
        "struct Item { long payload[1]; ~Item(); };\nItem* items();",
        """static Item* start;
Item* items() { return start = new Item[3]; }
Item::~Item() { std::printf("element=%d ", this == start ? 0 : this == start+1 ? 1 : this == start+2 ? 2 : -1); }""",
    ),
    "map.exception": (
        "struct Category {}; struct Problem : public Category {};\nvoid raise_problem();",
        """namespace { struct Cleanup { ~Cleanup() { std::puts("provider cleanup"); } }; }
void raise_problem() { Cleanup scope; throw Problem(); }""",
    ),
}

CLIENTS = {
    "pressure": """Words w = {2,7}; Reals r = {2,7};
std::printf("%ld %ld %ld %.0f %.0f %.0f\\n", gp4(1,2,3,4,w,9), gp5(1,2,3,4,5,w,9), gp6(1,2,3,4,5,6,w,9),
            fp6(1,2,3,4,5,6,r,9), fp7(1,2,3,4,5,6,7,r,9), fp8(1,2,3,4,5,6,7,8,r,9));""",
    "data": """Record* r = record(); int Record::*local = &Record::left;
std::printf("%d %d\\n", r->*local, r->*member());""",
    "method": """Methods* m = methods(); int (Methods::*f)() = &Methods::first;
std::printf("%d\\n", (m->*f)());""",
    "array": "delete[] items();",
    "exception": """struct Cleanup { ~Cleanup() { std::puts("client cleanup"); } };
try { Cleanup scope; raise_problem(); }
catch (const Category&) { std::puts("category"); }
catch (...) { std::puts("fallback"); }""",
}
