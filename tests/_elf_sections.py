"""Write a minimal ELF64 shared object for tests that inspect section contents."""

import struct
from pathlib import Path


def write_elf_sections(
    path: Path, sections: list[tuple[str, int, bytes]], *, machine: int = 62
) -> Path:
    shstrtab = b"\x00" + b"".join(n.encode() + b"\x00" for n, _t, _c in sections)
    ehsize, shentsize = 64, 64

    # Layout: ehdr | each section's content | shstrtab | section headers.
    body = bytearray()
    offsets: list[tuple[int, int]] = []
    for _n, _t, content in sections:
        offsets.append((ehsize + len(body), len(content)))
        body += content
    shstrtab_off = ehsize + len(body)
    body += shstrtab
    sh_off = ehsize + len(body)

    header = bytearray(ehsize)
    header[0:4] = b"\x7fELF"
    header[4] = 2  # ELFCLASS64
    header[5] = 1  # ELFDATA2LSB
    header[6] = 1  # EV_CURRENT
    header[16:18] = struct.pack("<H", 3)  # ET_DYN
    header[18:20] = struct.pack("<H", machine)  # defaults to EM_X86_64
    header[20:24] = struct.pack("<I", 1)
    header[40:48] = struct.pack("<Q", sh_off)
    header[52:54] = struct.pack("<H", ehsize)
    header[58:60] = struct.pack("<H", shentsize)
    header[60:62] = struct.pack("<H", len(sections) + 2)
    header[62:64] = struct.pack("<H", len(sections) + 1)

    shdrs = [bytes(shentsize)]  # SHT_NULL
    section_indices = {name: i for i, (name, _, _) in enumerate(sections, 1)}
    name_off = 1
    for (name, sh_type, _c), (off, size) in zip(sections, offsets, strict=True):
        link = section_indices[".strtab"] if sh_type == 2 else 0
        entry_size = 24 if sh_type == 2 else 0  # ELF64 Elf_Sym
        shdrs.append(
            struct.pack(
                "<IIQQQQIIQQ",
                name_off,
                sh_type,
                0,
                0,
                off,
                size,
                link,
                0,
                1,
                entry_size,
            )
        )
        name_off += len(name) + 1
    # The .shstrtab section itself, last, as the header's shstrndx says.
    shdrs.append(
        struct.pack("<IIQQQQIIQQ", 0, 3, 0, 0, shstrtab_off, len(shstrtab), 0, 0, 1, 0)
    )
    path.write_bytes(bytes(header) + bytes(body) + b"".join(shdrs))
    return path
