### Fixed

- **Removing a private member function that only the library calls is no longer a
  break.** A client can call an exported private, non-virtual member only through
  code in the headers: an inline or template body, a friend's body, a default
  argument or an initializer. When the old headers hold no such call, the removal
  is recorded with the reason `private-internal-unreachable` and does not change
  the verdict. The headers' default arguments, default member initializers,
  variable initializers and in-class friend bodies are now read for this and for
  the exports that public headers reach.
