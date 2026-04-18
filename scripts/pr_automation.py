#!/usr/bin/env python3
"""
PR Automation Utility — AI Agents for Beginners
================================================
This module automates the full pull-request lifecycle:
  • create_branch       – create a feature / fix branch from main
  • add_new_function    – scaffold a new lesson utility function and commit it
  • fix_notebook_errors – scan notebooks for common errors and auto-fix them
  • open_pull_request   – push the branch and open a GitHub PR via the API
  • run_pipeline        – orchestrate all steps end-to-end
"""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib import request, error as urllib_error

# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
GITHUB_API = "https://api.github.com"


def _env(key: str, required: bool = True) -> str:
    """Read an environment variable, raising if missing and required."""
    value = os.environ.get(key, "")
    if required and not value:
        sys.exit(f"[pr_automation] ERROR: required environment variable '{key}' is not set.")
    return value


def _run(cmd: list[str], cwd: Optional[Path] = None, check: bool = True) -> subprocess.CompletedProcess:
    """Run a subprocess command and return its result."""
    cwd = cwd or REPO_ROOT
    print(f"[pr_automation] $ {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    if check and result.returncode != 0:
        print(result.stdout)
        print(result.stderr, file=sys.stderr)
        sys.exit(f"[pr_automation] Command failed: {' '.join(cmd)}")
    return result


def _github_api(
    method: str,
    path: str,
    payload: Optional[dict] = None,
    token: str = "",
) -> dict:
    """Make a GitHub REST API call and return the parsed JSON response."""
    url = f"{GITHUB_API}{path}"
    data = json.dumps(payload).encode() if payload else None
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with request.urlopen(req) as resp:
            body = resp.read().decode()
            return json.loads(body) if body else {}
    except urllib_error.HTTPError as exc:
        body = exc.read().decode()
        print(f"[pr_automation] GitHub API error {exc.code}: {body}", file=sys.stderr)
        return {}


# ---------------------------------------------------------------------------
# Step 1 — Create a branch
# ---------------------------------------------------------------------------

def create_branch(branch_name: str, base: str = "main") -> str:
    """
    Create a new git branch from *base* if it does not already exist.

    Parameters
    ----------
    branch_name : str
        Desired branch name (will be slugified automatically).
    base : str
        Source branch to branch off from (default: "main").

    Returns
    -------
    str
        The actual branch name that was created / already existed.
    """
    # Slugify: lowercase, spaces → dashes, strip special chars
    slug = re.sub(r"[^a-z0-9-]", "", branch_name.lower().replace(" ", "-"))
    slug = re.sub(r"-+", "-", slug).strip("-")
    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    full_name = f"feature/{slug}-{timestamp}"

    # Fetch latest remote state
    _run(["git", "fetch", "origin", base], check=False)

    # Make sure we start from the latest main
    _run(["git", "checkout", base])
    _run(["git", "pull", "origin", base], check=False)

    # Create and switch to new branch
    _run(["git", "checkout", "-b", full_name])
    print(f"[pr_automation] ✅ Branch created: {full_name}")
    return full_name


# ---------------------------------------------------------------------------
# Step 2 — Add a new utility function
# ---------------------------------------------------------------------------

FUNCTION_TEMPLATE = '''\
"""
{module_doc}

Generated automatically by pr_automation.py — {timestamp}
"""

from __future__ import annotations

import os
from typing import Any


def {func_name}({params}) -> Any:
    """
    {docstring}

    Parameters
    ----------
    {param_docs}

    Returns
    -------
    Any
        Result of the operation.

    Example
    -------
    >>> result = {func_name}()
    >>> print(result)
    """
    # TODO: implement {func_name}
    raise NotImplementedError(
        f"{{__name__}}.{func_name} has not been implemented yet."
    )
'''


def add_new_function(
    func_name: str,
    description: str,
    target_dir: str = "scripts",
    params: str = "",
) -> Path:
    """
    Scaffold a new Python function file and stage it with git.

    Parameters
    ----------
    func_name : str
        Snake-case name for the new function and file.
    description : str
        Short description used as docstring and module doc.
    target_dir : str
        Repo-relative directory where the file will be created.
    params : str
        Comma-separated parameter names (optional).

    Returns
    -------
    Path
        Absolute path to the newly created file.
    """
    # Normalise
    func_name = re.sub(r"[^a-z0-9_]", "_", func_name.lower()).strip("_")
    target_path = REPO_ROOT / target_dir / f"{func_name}.py"
    target_path.parent.mkdir(parents=True, exist_ok=True)

    # Build parameter docs
    param_list = [p.strip() for p in params.split(",") if p.strip()]
    param_docs = "\n    ".join(f"{p} : Any\n        Description of {p}." for p in param_list) or "None"
    params_str = ", ".join(param_list)

    content = FUNCTION_TEMPLATE.format(
        module_doc=description,
        timestamp=datetime.utcnow().isoformat(timespec="seconds") + "Z",
        func_name=func_name,
        params=params_str,
        docstring=description,
        param_docs=param_docs,
    )

    target_path.write_text(content, encoding="utf-8")
    print(f"[pr_automation] ✅ New function file created: {target_path.relative_to(REPO_ROOT)}")

    # Stage the new file
    _run(["git", "add", str(target_path)])
    _run(["git", "commit", "-m", f"feat: add {func_name} function scaffold"])
    return target_path


# ---------------------------------------------------------------------------
# Step 3 — Fix common notebook errors
# ---------------------------------------------------------------------------

COMMON_FIXES = [
    # Fix 1: bare 'except:' → 'except Exception:'
    (r"\bexcept\s*:", "except Exception:"),
    # Fix 2: Python 2-style print statements → print()
    (r"^(\s*)print\s+([\"'])(.+?)\2\s*$", r"\1print(\2\3\2)"),
    # Fix 3: os.environ[key] without default → os.environ.get(key, "")
    (r'os\.environ\[([^\]]+)\]', r'os.environ.get(\1, "")'),
]


def _fix_source_lines(source_lines: list[str]) -> tuple[list[str], int]:
    """Apply COMMON_FIXES to a list of source lines; return (fixed, count)."""
    fixed = []
    count = 0
    for line in source_lines:
        new_line = line
        for pattern, replacement in COMMON_FIXES:
            result = re.sub(pattern, replacement, new_line)
            if result != new_line:
                count += 1
                new_line = result
        fixed.append(new_line)
    return fixed, count


def fix_notebook_errors(lesson_glob: str = "**/*.ipynb") -> int:
    """
    Scan all Jupyter notebooks matching *lesson_glob* and apply automatic
    fixes for common coding errors.  Modified notebooks are staged with git.

    Parameters
    ----------
    lesson_glob : str
        Glob pattern relative to repo root for notebooks to scan.

    Returns
    -------
    int
        Total number of fixes applied across all notebooks.
    """
    notebooks = list(REPO_ROOT.glob(lesson_glob))
    # Exclude hidden directories (e.g. .git, node_modules)
    notebooks = [nb for nb in notebooks if ".git" not in nb.parts and "node_modules" not in nb.parts]

    total_fixes = 0
    modified_files: list[Path] = []

    for nb_path in sorted(notebooks):
        try:
            raw = nb_path.read_text(encoding="utf-8")
            nb = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            print(f"[pr_automation] ⚠️  Skipping {nb_path.name}: {exc}")
            continue

        file_fixes = 0
        for cell in nb.get("cells", []):
            if cell.get("cell_type") != "code":
                continue
            source = cell.get("source", [])
            if isinstance(source, str):
                source = source.splitlines(keepends=True)
            fixed, count = _fix_source_lines(source)
            if count:
                cell["source"] = fixed
                file_fixes += count

        if file_fixes:
            nb_path.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            _run(["git", "add", str(nb_path)])
            modified_files.append(nb_path)
            total_fixes += file_fixes
            print(f"[pr_automation] 🔧 {nb_path.relative_to(REPO_ROOT)}: {file_fixes} fix(es)")

    if modified_files:
        _run([
            "git", "commit", "-m",
            f"fix: auto-fix {total_fixes} notebook error(s) in {len(modified_files)} file(s)",
        ])
        print(f"[pr_automation] ✅ Total fixes committed: {total_fixes}")
    else:
        print("[pr_automation] ✅ No notebook errors found.")

    return total_fixes


# ---------------------------------------------------------------------------
# Step 4 — Open a Pull Request on GitHub
# ---------------------------------------------------------------------------

def open_pull_request(
    branch_name: str,
    title: str,
    body: str,
    base: str = "main",
    owner: str = "",
    repo: str = "",
    token: str = "",
    draft: bool = False,
    labels: Optional[list[str]] = None,
) -> str:
    """
    Push the current branch to origin and open a pull request via the GitHub API.

    Parameters
    ----------
    branch_name : str
        Branch to use as the PR head.
    title : str
        PR title.
    body : str
        PR description in Markdown.
    base : str
        Target branch (default "main").
    owner : str
        GitHub repo owner.  Falls back to GITHUB_OWNER env var.
    repo : str
        GitHub repo name.  Falls back to GITHUB_REPO env var.
    token : str
        GitHub token.  Falls back to GITHUB_TOKEN env var.
    draft : bool
        Whether to open the PR as a draft.
    labels : list[str] | None
        Labels to add after creating the PR.

    Returns
    -------
    str
        URL of the created pull request (empty string on failure).
    """
    owner = owner or _env("GITHUB_OWNER", required=False) or "microsoft"
    repo = repo or _env("GITHUB_REPO", required=False) or "ai-agents-for-beginners"
    token = token or _env("GITHUB_TOKEN", required=False)

    # Push branch
    _run(["git", "push", "-u", "origin", branch_name], check=False)

    if not token:
        print("[pr_automation] ⚠️  No GITHUB_TOKEN — skipping API call; branch pushed only.")
        return ""

    payload = {
        "title": title,
        "body": body,
        "head": branch_name,
        "base": base,
        "draft": draft,
    }

    pr_data = _github_api("POST", f"/repos/{owner}/{repo}/pulls", payload, token)
    pr_url = pr_data.get("html_url", "")
    pr_number = pr_data.get("number")

    if pr_url:
        print(f"[pr_automation] ✅ Pull request created: {pr_url}")
    else:
        print("[pr_automation] ⚠️  PR creation failed or returned no URL.")
        return ""

    # Optionally apply labels
    if labels and pr_number:
        _github_api(
            "POST",
            f"/repos/{owner}/{repo}/issues/{pr_number}/labels",
            {"labels": labels},
            token,
        )
        print(f"[pr_automation] 🏷  Labels applied: {labels}")

    return pr_url


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------

def run_pipeline(
    branch_name: str,
    func_name: str,
    func_description: str,
    pr_title: str,
    pr_body: str,
    fix_notebooks: bool = True,
    draft: bool = False,
    labels: Optional[list[str]] = None,
) -> str:
    """
    Orchestrate all automation steps:
      1. create_branch
      2. add_new_function
      3. fix_notebook_errors  (optional)
      4. open_pull_request

    Returns the PR URL (empty string if not created).
    """
    print("\n" + "=" * 60)
    print("  PR Automation Pipeline — AI Agents for Beginners")
    print("=" * 60 + "\n")

    # Step 1
    print("── Step 1/4: Create branch ──")
    actual_branch = create_branch(branch_name)

    # Step 2
    print("\n── Step 2/4: Scaffold new function ──")
    add_new_function(func_name, func_description)

    # Step 3
    if fix_notebooks:
        print("\n── Step 3/4: Fix notebook errors ──")
        fix_notebook_errors()
    else:
        print("\n── Step 3/4: Skipped (fix_notebooks=False) ──")

    # Step 4
    print("\n── Step 4/4: Open pull request ──")
    pr_url = open_pull_request(
        branch_name=actual_branch,
        title=pr_title,
        body=pr_body,
        draft=draft,
        labels=labels or ["needs-review", "automated-pr"],
    )

    print("\n" + "=" * 60)
    print("  Pipeline complete!")
    if pr_url:
        print(f"  PR URL: {pr_url}")
    print("=" * 60 + "\n")
    return pr_url


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pr_automation",
        description="Automate branch creation, feature scaffolding, error fixes, and PR opening.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # --- branch ---
    p_branch = sub.add_parser("branch", help="Create a new feature branch")
    p_branch.add_argument("name", help="Human-readable branch name")
    p_branch.add_argument("--base", default="main", help="Base branch (default: main)")

    # --- function ---
    p_func = sub.add_parser("function", help="Scaffold a new Python function file")
    p_func.add_argument("name", help="Function name (snake_case)")
    p_func.add_argument("description", help="Short description / docstring")
    p_func.add_argument("--dir", default="scripts", help="Target directory (default: scripts)")
    p_func.add_argument("--params", default="", help="Comma-separated parameter names")

    # --- fix ---
    p_fix = sub.add_parser("fix", help="Auto-fix common errors in Jupyter notebooks")
    p_fix.add_argument("--glob", default="**/*.ipynb", help="Notebook glob pattern")

    # --- pr ---
    p_pr = sub.add_parser("pr", help="Push branch and open a GitHub pull request")
    p_pr.add_argument("branch", help="Branch name to push and PR")
    p_pr.add_argument("title", help="PR title")
    p_pr.add_argument("body", help="PR body (Markdown)")
    p_pr.add_argument("--base", default="main")
    p_pr.add_argument("--owner", default="")
    p_pr.add_argument("--repo", default="")
    p_pr.add_argument("--draft", action="store_true")
    p_pr.add_argument("--labels", nargs="*", default=["needs-review"])

    # --- pipeline ---
    p_pipe = sub.add_parser("pipeline", help="Run the full automation pipeline")
    p_pipe.add_argument("--branch", required=True, help="Feature branch name")
    p_pipe.add_argument("--func-name", required=True, dest="func_name")
    p_pipe.add_argument("--func-desc", required=True, dest="func_desc")
    p_pipe.add_argument("--pr-title", required=True, dest="pr_title")
    p_pipe.add_argument("--pr-body", default="Automated PR from pr_automation.py", dest="pr_body")
    p_pipe.add_argument("--no-fix-notebooks", action="store_true")
    p_pipe.add_argument("--draft", action="store_true")
    p_pipe.add_argument("--labels", nargs="*", default=["needs-review", "automated-pr"])

    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()

    if args.command == "branch":
        create_branch(args.name, args.base)

    elif args.command == "function":
        add_new_function(args.name, args.description, args.dir, args.params)

    elif args.command == "fix":
        fix_notebook_errors(args.glob)

    elif args.command == "pr":
        open_pull_request(
            branch_name=args.branch,
            title=args.title,
            body=args.body,
            base=args.base,
            owner=args.owner,
            repo=args.repo,
            draft=args.draft,
            labels=args.labels,
        )

    elif args.command == "pipeline":
        run_pipeline(
            branch_name=args.branch,
            func_name=args.func_name,
            func_description=args.func_desc,
            pr_title=args.pr_title,
            pr_body=args.pr_body,
            fix_notebooks=not args.no_fix_notebooks,
            draft=args.draft,
            labels=args.labels,
        )


if __name__ == "__main__":
    main()
