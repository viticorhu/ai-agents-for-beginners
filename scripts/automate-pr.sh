#!/usr/bin/env bash
# =============================================================================
# automate-pr.sh — PR Automation CLI Wrapper
# AI Agents for Beginners | github.com/microsoft/ai-agents-for-beginners
# =============================================================================
#
# USAGE
#   ./scripts/automate-pr.sh [COMMAND] [OPTIONS]
#
# COMMANDS
#   branch    <name>                    Create a feature branch
#   function  <name> <description>      Scaffold a new Python function file
#   fix       [--glob PATTERN]          Auto-fix Jupyter notebook errors
#   pr        <branch> <title> <body>   Push branch & open GitHub PR
#   pipeline  --branch NAME \           Run full end-to-end automation
#             --func-name NAME \
#             --func-desc DESC \
#             --pr-title TITLE \
#             [--pr-body BODY] \
#             [--draft] \
#             [--labels l1,l2]
#   help                                Show this help message
#
# ENVIRONMENT VARIABLES
#   GITHUB_TOKEN   (required for PR creation)
#   GITHUB_OWNER   (default: microsoft)
#   GITHUB_REPO    (default: ai-agents-for-beginners)
#
# EXAMPLES
#   # Create a branch
#   ./scripts/automate-pr.sh branch "add-validate-config"
#
#   # Scaffold a new function
#   ./scripts/automate-pr.sh function validate_agent_config \
#     "Validates an AI agent configuration dictionary."
#
#   # Fix notebook errors
#   ./scripts/automate-pr.sh fix --glob "04-tool-use/**/*.ipynb"
#
#   # Full pipeline
#   ./scripts/automate-pr.sh pipeline \
#     --branch "add-agent-validator" \
#     --func-name "validate_agent_config" \
#     --func-desc "Validates an AI agent configuration dictionary." \
#     --pr-title "[Feature] Add agent config validator" \
#     --labels "needs-review,enhancement"
#
# =============================================================================

set -euo pipefail

# ── Resolve repo root ────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# ── Color helpers ─────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; BOLD='\033[1m'; RESET='\033[0m'

info()    { echo -e "${CYAN}[automate-pr]${RESET} $*"; }
success() { echo -e "${GREEN}[automate-pr] ✅${RESET} $*"; }
warn()    { echo -e "${YELLOW}[automate-pr] ⚠️${RESET}  $*"; }
error()   { echo -e "${RED}[automate-pr] ❌ ERROR:${RESET} $*" >&2; exit 1; }

# ── Pre-flight checks ─────────────────────────────────────────────────────────
check_python() {
  if ! command -v python3 &>/dev/null; then
    error "python3 is required but not found. Install Python 3.12+."
  fi
  local version
  version=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
  info "Python version: $version"
}

check_git() {
  if ! command -v git &>/dev/null; then
    error "git is required but not found."
  fi
  if ! git -C "$REPO_ROOT" rev-parse --git-dir &>/dev/null; then
    error "Not inside a git repository: $REPO_ROOT"
  fi
}

check_token_warn() {
  if [[ -z "${GITHUB_TOKEN:-}" ]]; then
    warn "GITHUB_TOKEN is not set. PR creation step will be skipped."
  fi
}

# ── Usage / help ──────────────────────────────────────────────────────────────
usage() {
  echo -e "${BOLD}automate-pr.sh${RESET} — PR Automation CLI for AI Agents for Beginners"
  echo ""
  echo -e "${BOLD}Usage:${RESET}"
  echo "  ./scripts/automate-pr.sh COMMAND [OPTIONS]"
  echo ""
  echo -e "${BOLD}Commands:${RESET}"
  echo "  branch   <name>                    Create a new feature branch"
  echo "  function <name> <description>      Scaffold a Python function file"
  echo "  fix      [--glob PATTERN]          Auto-fix Jupyter notebook errors"
  echo "  pr       <branch> <title> <body>   Push branch and open a GitHub PR"
  echo "  pipeline [OPTIONS]                 Full end-to-end automation pipeline"
  echo "  help                               Show this message"
  echo ""
  echo -e "${BOLD}Pipeline options:${RESET}"
  echo "  --branch    NAME       Feature branch name (required)"
  echo "  --func-name NAME       Function name in snake_case (required)"
  echo "  --func-desc DESC       Function description (required)"
  echo "  --pr-title  TITLE      PR title (required)"
  echo "  --pr-body   BODY       PR body Markdown (optional)"
  echo "  --draft                Open PR as draft"
  echo "  --no-fix               Skip notebook error fixing"
  echo "  --labels    l1,l2      Comma-separated labels"
  echo ""
  echo -e "${BOLD}Environment variables:${RESET}"
  echo "  GITHUB_TOKEN   GitHub personal access token (for PR creation)"
  echo "  GITHUB_OWNER   Repository owner (default: microsoft)"
  echo "  GITHUB_REPO    Repository name (default: ai-agents-for-beginners)"
  echo ""
  echo -e "${BOLD}Examples:${RESET}"
  echo "  ./scripts/automate-pr.sh branch 'add-agent-memory'"
  echo "  ./scripts/automate-pr.sh function store_agent_memory 'Persist agent memory to disk'"
  echo "  ./scripts/automate-pr.sh fix --glob '08-multi-agent/**/*.ipynb'"
  echo "  ./scripts/automate-pr.sh pipeline \\"
  echo "    --branch 'feat-agent-memory' \\"
  echo "    --func-name 'store_agent_memory' \\"
  echo "    --func-desc 'Persist agent memory to disk' \\"
  echo "    --pr-title '[Lesson-13] Add agent memory store helper'"
}

# ── run python helper ─────────────────────────────────────────────────────────
run_py() {
  python3 "$REPO_ROOT/scripts/pr_automation.py" "$@"
}

# ── Command: branch ───────────────────────────────────────────────────────────
cmd_branch() {
  local name="${1:-}"
  [[ -z "$name" ]] && error "Usage: automate-pr.sh branch <name>"
  info "Creating feature branch: $name"
  run_py branch "$name"
  success "Branch created."
}

# ── Command: function ─────────────────────────────────────────────────────────
cmd_function() {
  local name="${1:-}" desc="${2:-}"
  [[ -z "$name" || -z "$desc" ]] && error "Usage: automate-pr.sh function <name> <description>"
  info "Scaffolding function: $name"
  run_py function "$name" "$desc"
  success "Function file created and staged."
}

# ── Command: fix ──────────────────────────────────────────────────────────────
cmd_fix() {
  local glob="**/*.ipynb"
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --glob) glob="$2"; shift 2 ;;
      *) error "Unknown option for 'fix': $1" ;;
    esac
  done
  info "Scanning notebooks (glob: $glob) for common errors..."
  run_py fix --glob "$glob"
  success "Notebook error scan complete."
}

# ── Command: pr ───────────────────────────────────────────────────────────────
cmd_pr() {
  local branch="${1:-}" title="${2:-}" body="${3:-}"
  [[ -z "$branch" || -z "$title" || -z "$body" ]] && \
    error "Usage: automate-pr.sh pr <branch> <title> <body>"
  check_token_warn
  info "Opening PR for branch: $branch"
  run_py pr "$branch" "$title" "$body"
  success "Pull request opened."
}

# ── Command: pipeline ─────────────────────────────────────────────────────────
cmd_pipeline() {
  local branch="" func_name="" func_desc="" pr_title=""
  local pr_body="🤖 Automated PR from automate-pr.sh"
  local draft_flag="" no_fix="false"
  local labels="needs-review,automated-pr"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --branch)    branch="$2";    shift 2 ;;
      --func-name) func_name="$2"; shift 2 ;;
      --func-desc) func_desc="$2"; shift 2 ;;
      --pr-title)  pr_title="$2";  shift 2 ;;
      --pr-body)   pr_body="$2";   shift 2 ;;
      --draft)     draft_flag="--draft"; shift ;;
      --no-fix)    no_fix="true";  shift ;;
      --labels)    labels="$2";    shift 2 ;;
      *) error "Unknown pipeline option: $1" ;;
    esac
  done

  [[ -z "$branch" ]]    && error "--branch is required for pipeline"
  [[ -z "$func_name" ]] && error "--func-name is required for pipeline"
  [[ -z "$func_desc" ]] && error "--func-desc is required for pipeline"
  [[ -z "$pr_title" ]]  && error "--pr-title is required for pipeline"

  check_token_warn

  # Convert comma-separated labels to space-separated for arg label_args=""
  IFS=',' read -ra LBLS <<< "$labels"
  for lbl in "${LBLS[@]}"; do
    label_args="$label_args $lbl"
  done

  local no_fix_flag=""
  [[ "$no_fix" == "true" ]] && no_fix_flag="--no-fix-notebooks"

  info "Running full PR automation pipeline..."
  run_py pipeline \
    --branch    "$branch" \
    --func-name "$func_name" \
    --func-desc "$func_desc" \
    --pr-title  "$pr_title" \
    --pr-body   "$pr_body" \
    $no_fix_flag \
    $draft_flag \
    --labels    $label_args

  success "Pipeline complete!"
}

# ── Main entry point ──────────────────────────────────────────────────────────
main() {
  check_python
  check_git

  local command="${1:-help}"
  shift || true

  case "$command" in
    branch)   cmd_branch   "$@" ;;
    function) cmd_function  "$@" ;;
    fix)      cmd_fix       "$@" ;;
    pr)       cmd_pr        "$@" ;;
    pipeline) cmd_pipeline  "$@" ;;
    help|-h|--help) usage ;;
    *)
      warn "Unknown command: $command"
      echo ""
      usage
      exit 1
      ;;
  esac
}

main "$@"
