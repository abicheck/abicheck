#!/usr/bin/env bash
# Install the pinned Intel offline compiler for SYCL PVC and BMG images.
# Prints the directory to put on PATH. Compiling these images needs no GPU.
set -euo pipefail

install_dir="${1:?Usage: scripts/install_intel_sycl_aot.sh PREFIX}"
mkdir -p "$install_dir/bin" "$install_dir/root"
install_dir="$(cd "$install_dir" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

install_deb() {
  local url="$1" digest="$2"
  local package="$work/package.deb"
  curl --proto '=https' --proto-redir '=https' -fsSL --retry 4 "$url" -o "$package"
  printf '%s  %s\n' "$digest" "$package" | sha256sum -c - >&2
  dpkg-deb -x "$package" "$install_dir/root"
}

# The published dependencies are extracted under the prefix. They do not
# replace the runner's system graphics or OpenCL packages.
compute_runtime="https://github.com/intel/compute-runtime/releases/download/26.44.40734.8"
graphics_compiler="https://github.com/intel/intel-graphics-compiler/releases/download/v2.43.9"
install_deb "$compute_runtime/intel-ocloc_26.44.40734.8-0_amd64.deb" \
  fc73b67627c85682c2f9c47266f30fe20922801a65e62f863923af07fd67617e
install_deb "$compute_runtime/libigdgmm12_22.10.2_amd64.deb" \
  053fceadb84a1d2f9a30a0d1bc9b16424b3f1a90cc49900fcd80aadcf25c8a4d
install_deb "$graphics_compiler/intel-igc-core-2_2.43.9%2B23453_amd64.deb" \
  552916f771d8ec69a04e88f7c5a760f29c9cb2302dbf721ebde2144eae94817f
install_deb "$graphics_compiler/intel-igc-opencl-2_2.43.9%2B23453_amd64.deb" \
  aec09bf2e1f30f6bfb79597a42b3f7d9935c5835c5cfbf863f28ceff48fc88d6

cat > "$install_dir/bin/ocloc" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../root" && pwd)"
export LD_LIBRARY_PATH="$root/usr/local/lib:$root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$root/usr/bin/ocloc-26.44.1" "$@"
WRAPPER
chmod +x "$install_dir/bin/ocloc"
"$install_dir/bin/ocloc" ids pvc >&2
"$install_dir/bin/ocloc" ids bmg >&2
echo "$install_dir/bin"
