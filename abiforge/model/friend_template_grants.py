# SPDX-License-Identifier: Apache-2.0
"""A consumer that uses access granted by a class-template friend."""

from .single_factor_edits import HeaderEdit


def friend_template_grant_edit() -> HeaderEdit:
    before = """#include <type_traits>
namespace api {
namespace detail {
template<class Target> struct Access {
  int read(const Target &value) const { return value.read(); }
};
template<class Target> struct Retained {};
}
template<class T, bool View, class = void> class Node;
template<class T, bool View>
class Node<T, View, std::enable_if_t<View == false>> {
public:
  int stable() const { return 1; }
private:
  template<class Target> friend class detail::Access;
  template<class Target> friend class detail::Retained;
  int read() const { return 2; }
};
}
"""
    return HeaderEdit(
        "friend-template-grant-removed",
        "friend declaration",
        before,
        before.replace("  template<class Target> friend class detail::Access;\n", ""),
        "using Target = api::Node<int, false>;\n"
        "int observe(const Target &value) { return api::detail::Access<Target>{}.read(value); }\n",
        since=2014,
    )
