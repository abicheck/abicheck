### Fixed

- **A withdrawn friend class is reported** — a class that stops befriending a
  class no header and no library defines now reads as
  `class_template_friend_removed`: a caller that defines that class loses
  access to the private members. Both header backends record friend
  declarations; a friend the library defines stays quiet.
