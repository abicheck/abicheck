// Built without the public header: its vendored roots are not on the
// compiler path, and the parse of the installed tree is what the shape tests.
namespace eve { struct wide { int lanes; }; }
namespace fmt { struct spec { int width; }; }
int svs_lanes(const eve::wide* w) { return w->lanes; }
int svs_width(const fmt::spec* s) { return s->width; }
