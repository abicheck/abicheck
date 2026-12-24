#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

# Both TLC jobs run on Linux x86-64. Fetch the same Temurin JRE directly
# from its release so installation can also work during Adoptium API outages.
release='21.0.5_11'
archive="OpenJDK21U-jre_x64_linux_hotspot_${release}.tar.gz"
digest='553dda64b3b1c3c16f8afe402377ffebe64fb4a1721a46ed426a91fd18185e62'
work="$(mktemp -d "${RUNNER_TEMP}/tlc-java.XXXXXXXX")"
java_home="${work}/jre"
mkdir -p "$java_home"

curl --fail --silent --show-error --location --retry 3 --output "${work}/${archive}" \
  "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-${release/_/%2B}/${archive}"
printf '%s  %s\n' "$digest" "${work}/${archive}" | sha256sum --check -
tar -xzf "${work}/${archive}" -C "$java_home" --strip-components=1

"${java_home}/bin/java" -version 2>&1 | tee "${work}/java-version.txt"
grep -Fq "openjdk version \"${release%_*}\"" "${work}/java-version.txt"
printf 'JAVA_HOME=%s\n' "$java_home" >> "$GITHUB_ENV"
printf '%s\n' "${java_home}/bin" >> "$GITHUB_PATH"
