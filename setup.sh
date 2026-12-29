#!/usr/bin/env bash
# Source this file to resolve the same verified runtime used by builds/workers.

_hadronization_setup() {
  local script_file repo_root runtime_exports
  if [[ -n "${BASH_SOURCE[0]:-}" ]]; then
    script_file="${BASH_SOURCE[0]}"
  elif [[ -n "${ZSH_VERSION:-}" ]]; then
    script_file="${(%):-%x}"
  else
    printf 'ERROR: setup.sh: source this file in Bash or Zsh\n' >&2
    return 1
  fi

  repo_root="$(cd -- "$(dirname -- "$script_file")" && pwd -P)" || return 1
  runtime_exports="$("${PYTHON:-python3}" "$repo_root/pipeline/generate/runtime.py" shell)" || {
    printf 'ERROR: setup.sh: runtime resolution failed\n' >&2
    return 1
  }
  eval "$runtime_exports"
}

# Cleanup must not turn a failed setup into a successful source command.
if _hadronization_setup; then
  unset -f _hadronization_setup
else
  unset -f _hadronization_setup
  return 1 2>/dev/null || exit 1
fi
