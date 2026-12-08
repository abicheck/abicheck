from __future__ import annotations

import warnings

import pytest
from defusedxml.ElementTree import fromstring

from abicheck.dumper import dump
from abicheck.elf_metadata import ElfMetadata
from abicheck.model import Visibility


def test_dump_without_headers_logs_info_and_returns_exported_symbols(
    tmp_path, monkeypatch, caplog
):
    so_path = tmp_path / "libfoo.so"
    so_path.write_bytes(b"\x7fELF")

    monkeypatch.setattr(
        "abicheck.dumper._pyelftools_exported_symbols",
        lambda _p: ({"z_sym", "a_sym"}, {"z_sym", "a_sym"}),
    )
    monkeypatch.setattr(
        "abicheck.elf_metadata.parse_elf_metadata", lambda _p: ElfMetadata()
    )
    monkeypatch.setattr("abicheck.dwarf_metadata.parse_dwarf_metadata", lambda _p: None)

    # ADR-035 P6: the header-less advisory is now an info log (no stderr spam on
    # every run), not a UserWarning. It must not warn, and must log the notice.
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with caplog.at_level("INFO", logger="abicheck.dumper"):
            snap = dump(so_path=so_path, headers=[], version="1.0")

    assert not any("No headers provided" in str(w.message) for w in caught)
    assert any("No headers provided" in rec.message for rec in caplog.records)
    assert [f.name for f in snap.declarations.functions] == ["a_sym", "z_sym"]
    assert all(f.visibility == Visibility.ELF_ONLY for f in snap.declarations.functions)


def test_dump_with_headers_uses_castxml_parser_results(tmp_path, monkeypatch):
    so_path = tmp_path / "libfoo.so"
    so_path.write_bytes(b"\x7fELF")
    header = tmp_path / "foo.h"
    header.write_text("void foo();\nvoid local();\n", encoding="utf-8")
    ast = fromstring("""\
<GCC_XML>
  <File id="f1"/>
  <Namespace id="_1" name="::"/>
  <FundamentalType id="_2" name="void"/>
  <FundamentalType id="_3" name="unsigned long" size="64" align="64"/>
  <Function id="_4" name="foo" mangled="_Z3foov" returns="_2" context="_1" file="f1"/>
  <Function id="_5" name="local" mangled="_Z5localv" returns="_2" context="_1" file="f1"/>
  <Typedef id="_6" name="SizeT" type="_3" context="_1" file="f1"/>
</GCC_XML>
""")
    ast[0].set("name", str(header))

    monkeypatch.setattr(
        "abicheck.dumper._pyelftools_exported_symbols",
        lambda _p: ({"_Z3foov"}, {"_Z3foov", "_Z5localv"}),
    )
    monkeypatch.setattr(
        "abicheck.extract.headers.castxml.backend.castxml_dump",
        lambda *_args, **_kwargs: ast,
    )
    monkeypatch.setattr(
        "abicheck.elf_metadata.parse_elf_metadata", lambda _p: ElfMetadata()
    )
    monkeypatch.setattr("abicheck.dwarf_metadata.parse_dwarf_metadata", lambda _p: None)

    # Pin the castxml backend: this test exercises the castxml parser path
    # specifically (auto would pick clang on a clang-only host).
    snap = dump(
        so_path=so_path,
        headers=[header],
        extra_includes=[tmp_path],
        version="2.0",
        header_backend="castxml",
    )

    assert snap.version == "2.0"
    assert {
        f.mangled: (f.visibility, f.return_type) for f in snap.declarations.functions
    } == {
        "_Z3foov": (Visibility.PUBLIC, "void"),
        "_Z5localv": (Visibility.ELF_ONLY, "void"),
    }
    assert snap.declarations.typedefs == {"SizeT": "unsigned long"}


def test_dump_with_headers_propagates_castxml_error(tmp_path, monkeypatch):
    so_path = tmp_path / "libfoo.so"
    so_path.write_bytes(b"\x7fELF")
    header = tmp_path / "foo.h"
    header.write_text("void foo();\n", encoding="utf-8")

    monkeypatch.setattr(
        "abicheck.dumper._pyelftools_exported_symbols", lambda _p: (set(), set())
    )
    monkeypatch.setattr(
        "abicheck.extract.headers.castxml.backend.castxml_dump",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("castxml failed")),
    )
    monkeypatch.setattr(
        "abicheck.elf_metadata.parse_elf_metadata", lambda _p: ElfMetadata()
    )
    monkeypatch.setattr("abicheck.dwarf_metadata.parse_dwarf_metadata", lambda _p: None)

    with pytest.raises(RuntimeError, match="castxml failed"):
        dump(so_path=so_path, headers=[header], version="1.0", header_backend="castxml")
