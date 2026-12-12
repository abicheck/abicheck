// Built without the public header: its vendored roots are not on the
// compiler path, and the parse of the installed tree is what the shape tests.
namespace eve { struct wide { int lanes; }; }
int svs_lanes(const eve::wide* w) { return w->lanes; }
