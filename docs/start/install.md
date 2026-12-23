---
doc_type: how-to
audience:
  - library-maintainer
level: beginner
lifecycle: active
generated: false
---

# Install abicheck

**Full installation (recommended)** — conda-forge bundles `abicheck` with `castxml`
and a compatible compiler toolchain, so header AST analysis (L2) works immediately:

```bash
conda create -n abicheck -c conda-forge python=3.12 abicheck "castxml=0.9"
conda activate abicheck
```

No extra manual dependency installation is required when using the conda-forge package.

**PyPI installation** requires the official CastXML 0.9.0 wheel and a local
C/C++ compiler for header analysis. Until the wheel is published on PyPI,
run `pixi run --locked -e scanner abicheck --version` from this checkout.
Once the wheel and corresponding ABICheck release are available, run

```bash
pip install abicheck
```

## Requirements

- Python 3.11+
- `castxml` + a C/C++ compiler — **required for header AST analysis** (all platforms)

All Python dependencies (`pyelftools`, `pefile`, `macholib`) come with the `abicheck` install.

> **Important:** `pip install abicheck` requires the maintained CastXML 0.9.0
> wheel. Any command that takes headers (`--header` / `-H`) also needs a working
> C/C++ compiler. Conda-forge remains useful when you want CastXML and a matching
> compiler toolchain managed together.

### Option A: conda-forge (recommended)

Conda-forge supplies CastXML together with a compatible compiler toolchain:

```bash
conda install -c conda-forge "castxml=0.9"
```

### Option B: pinned Ubuntu CI environment

The GitHub Action installs CastXML 0.9.0 with Clang 20.1.8 from conda-forge.
Run `bash action/install-castxml.sh` to reproduce the install on Ubuntu.

```bash
# macOS
brew install castxml
# plus Xcode Command Line Tools for clang
```

```powershell
# Windows (PowerShell, as administrator)
choco install castxml
# plus MSVC Build Tools (cl.exe) for PE/PDB debug-info analysis
```

### Option C: conda-forge abicheck environment

Already covered by the **Full installation** command at the top of this
page (`conda create -n abicheck -c conda-forge python=3.12 abicheck`) —
listed here too since it's also a valid answer to "how do I get `castxml`"
if you already have `abicheck` installed a different way and are switching.

## Install from source

```bash
git clone https://github.com/abicheck/abicheck.git
cd abicheck
pip install -e .
```

## Next

➡️ **[Run your first check](first-check.md)**
