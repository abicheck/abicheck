#!/usr/bin/env bash
# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Sourced by actions/fetch-base-artifact/run.sh and
# actions/fetch-main-snapshot/run.sh. Gathers facts only; `select-base`
# decides (abicheck.frontends.action.main_snapshot.select_stacked_base).
#
# GitHub builds the merge commit of a stacked pull request on the merge commit
# of the pull request below it, so HEAD's first parent is on no branch. The
# commits below it are not in a `fetch-depth: 2` checkout: ask the API, which
# leaves the checkout alone and needs no git credentials.

# Print `<sha>:<status>` for $1 and its first parents, stopping at the first
# one on branch $2. <status> is the compare API's status of the commit against
# that branch, or `lookup-failed`, which also ends the chain.
stack_chain() {
  local sha="$1" ref status links=0
  ref=$(python -I -c 'import sys, urllib.parse
print(urllib.parse.quote(sys.argv[1], safe=""))' "$2") || return 1
  while [[ -n "$sha" && "$links" -lt 100 ]]; do
    status=$(gh api "repos/$REPO/compare/$ref...$sha?per_page=1" --jq .status) \
      || status=lookup-failed
    printf '%s:%s\n' "$sha" "${status:-lookup-failed}"
    case "${status:-lookup-failed}" in identical|behind|lookup-failed) return 0 ;; esac
    sha=$(gh api "repos/$REPO/commits/$sha?per_page=1" --jq '.parents[0].sha // ""') \
      || { printf '%s\n' "unknown:lookup-failed"; return 0; }
    links=$((links + 1))
  done
}

# True for a pull request above the bottom of its stack. The bottom one
# targets the stack's base branch itself and needs no lookup.
is_stacked() {
  [[ -n "${STACK_BASE_REF:-}" && "${PULL_BASE_REF:-}" != "$STACK_BASE_REF" ]]
}
