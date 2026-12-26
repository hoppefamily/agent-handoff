# CI/CD

Four workflows live under `.github/workflows/`, and every check below really
runs in one of them — a check that is only documented is not a check.

| Workflow | Runs | Covers |
| --- | --- | --- |
| `pre-commit.yml` | `pre-commit` over **all** files | hygiene hooks, ruff lint + format, mypy, vulture, gitleaks on staged changes, shellcheck, markdownlint, the editor guardrail |
| `tests.yml` | `uv sync --locked`, then `pytest` | the test suite, on exactly the versions in `uv.lock` |
| `gitleaks.yml` | gitleaks over the commits a change adds, weekly over the whole history | secrets |
| `licenses.yml` | `make licenses` | the licence of every package `uv.lock` installs, against `licenses-allowed.txt` |

All four run on GitHub-hosted runners, with a read-only token and with every
action pinned to a commit. Keep it that way: a self-hosted runner on a public
repository executes the code of any pull request from a fork, and a mutable
action tag can be moved to other code. Dependabot keeps the pinned commits
current.

**Dependabot** proposes updates once a week, each release three days after it
was published. `dependabot-auto-merge.yml` turns on GitHub's auto-merge for a
minor or patch update, which then merges once every required check is green;
a major waits for a person. A merge made that way is pushed by the workflow's
token, and GitHub starts no workflow for such a push, so the checks on `main`
do not run for it: what was checked is the pull request. In `pyproject.toml`
Dependabot changes a requirement only when the new release falls outside it
(`versioning-strategy: increase-if-necessary`), so a dependency's floor stays
where it is and `uv.lock` alone moves.

`tests.yml` first looks at the files a pull request or push changed and
runs pytest only if one of them is something pytest reads: the skill, the
tests, the lifecycle rule, the dependencies or the pytest config. Otherwise
it reports green without running. The decision is a step inside the job, not
a `paths:` filter on the trigger, because a required check whose workflow
never starts leaves the pull request pending for good. Keep the step's file
list in line with what the suite reads.

Because `pre-commit.yml` runs with `--all-files`, the hooks judge the whole
repository, not just what a pull request touched. A check added here therefore
speaks about code that was already in the tree.

**Editor guardrail**: `.gitignore` keeps `.vscode/` and `.idea/` out, and the
`no-editor-files` hook fails the build if one is committed anyway — see
[editor-agnostic.md](editor-agnostic.md).

**Dead code**: `vulture` reports what nothing calls. `tests/` is deliberately
not among the scanned paths in `[tool.vulture]`, so a function whose only
caller is its own test counts as uncalled. See `make deadcode`.

**Scripts**: CI only lints them with shellcheck. After a change to `setup.sh` or
`new-upload-key.sh`, run them against a throwaway resource group
(`HANDOFF_RESOURCE_GROUP=agent-handoff-test`) and delete it afterwards.

## Pre-commit Setup

The repository includes a comprehensive pre-commit configuration with:

### Hygiene Hooks

- Trailing whitespace removal
- End-of-file fixing
- Merge conflict detection
- YAML/JSON/TOML validation
- Large file detection

### Security

- Branch protection (prevents direct commits to main)
- Secrets scanning with gitleaks

### Policy

- No committed editor files (`.vscode/`, `.idea/`)

### Python Quality

- Ruff linting and formatting
- MyPy type checking
- Vulture dead-code gate

### Local Development

To use pre-commit hooks locally:

```bash
# Install pre-commit (if not already installed)
uv tool install pre-commit

# Install the hooks
pre-commit install

# Run hooks on all files (optional)
pre-commit run --all-files
```

After installation, hooks will run automatically on each commit. You can bypass hooks temporarily with `git commit --no-verify` if needed.
