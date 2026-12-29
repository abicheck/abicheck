# SPDX-License-Identifier: Apache-2.0
"""Native fixture observer for its own glibc x86-64 relocation targets."""

RELOCATION_OBSERVER = r"""
// This fixture inspects only its own relocated x86-64 DSOs.
const void* relocation_target(void* handle, const char* name, unsigned type) {
    link_map* map;
    if (dlinfo(handle, RTLD_DI_LINKMAP, &map)) return nullptr;
    const Elf64_Sym* symbols = nullptr;
    const char* strings = nullptr;
    const Elf64_Rela* relocs = nullptr;
    std::size_t count = 0;
    const bool jump = type == R_X86_64_JUMP_SLOT;
    bool rela_plt = false;
    for (auto entry = map->l_ld; entry->d_tag != DT_NULL; ++entry) {
        switch (entry->d_tag) {
        case DT_SYMTAB: symbols = reinterpret_cast<const Elf64_Sym*>(entry->d_un.d_ptr); break;
        case DT_STRTAB: strings = reinterpret_cast<const char*>(entry->d_un.d_ptr); break;
        case DT_RELA:
            if (!jump) relocs = reinterpret_cast<const Elf64_Rela*>(entry->d_un.d_ptr);
            break;
        case DT_RELASZ:
            if (!jump) count = entry->d_un.d_val / sizeof(Elf64_Rela);
            break;
        case DT_JMPREL:
            if (jump) relocs = reinterpret_cast<const Elf64_Rela*>(entry->d_un.d_ptr);
            break;
        case DT_PLTREL: rela_plt = entry->d_un.d_val == DT_RELA; break;
        case DT_PLTRELSZ:
            if (jump) count = entry->d_un.d_val / sizeof(Elf64_Rela);
            break;
        }
    }
    if (!symbols || !strings || !relocs || (jump && !rela_plt)) return nullptr;
    for (std::size_t i = 0; i < count; ++i) {
        const auto& reloc = relocs[i];
        if (ELF64_R_TYPE(reloc.r_info) != type) continue;
        const auto& symbol = symbols[ELF64_R_SYM(reloc.r_info)];
        if (std::strcmp(strings + symbol.st_name, name) != 0) continue;
        Elf64_Addr address;
        std::memcpy(&address, reinterpret_cast<const void*>(map->l_addr + reloc.r_offset),
                    sizeof(address));
        return reinterpret_cast<const void*>(address);
    }
    return nullptr;
}

const void* bound_object(void* handle, const char* name) {
    return relocation_target(handle, name, R_X86_64_GLOB_DAT);
}
"""
