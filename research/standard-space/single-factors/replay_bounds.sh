#!/usr/bin/env bash
# Run from the repository root with abicheck, the project Python, GCC and Lake on PATH.
set -eu
out=${1:?provide an output directory}
mkdir -p "$out"
d=research/standard-space/single-factors
python "$d/literal_reduction.py" g++ --out "$out/literal-gcc.csv"
for family in scalar array function matrix exception indirect reference member method; do
    python "$d/parameter_spelling_grid.py" "$out/params-$family-full.csv" --family "$family"
    python "$d/parameter_spelling_grid.py" "$out/params-$family-compact.csv" --family "$family" --compact
    python "$d/parameter_spelling_grid.py" "$out/params-$family-outcomes.csv" --family "$family" --outcomes
done
python "$d/check_parameter_receipts.py" "$out"
bash "$d/binary-input-reduction.sh" > "$out/work-m1-full"
bash "$d/binary-input-reduction.sh" --compact > "$out/work-m1-compact"
python "$d/configuration_grid.py" "$out/work-full.csv"
cmp "$out/work-full.csv" "$d/configuration-grid.csv"
python "$d/configuration_grid.py" "$out/work-joint.csv" --compact-joint
python "$d/configuration_grid.py" "$out/work-separate.csv" --compact
for std in c17 c++17; do
    cc=gcc
    if [[ "$std" == c++17 ]]; then cc=g++; fi
    for mode in full compact; do
        flags=()
        if [[ "$mode" == compact ]]; then flags=(--compact-clients); fi
        python -m abiforge.run.linux_map_layout "$out/work-layout-$std-$mode.json" \
            --cc "$cc" --std "$std" "${flags[@]}"
    done
done
python -m abiforge.run.single_factors "$out/option-input-final.json" \
    --std c++23 --cc g++ --backend castxml --sweep-optimizers --audit-snapshot-inputs
python "$d/check_campaign_receipts.py" "$out"
