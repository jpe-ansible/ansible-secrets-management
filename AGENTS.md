# AI Agents Configuration

Ansible collection `dryvist.secrets_management`. README.md describes the roles, the layout,
and the checks.

## Working rules

- Role defaults hold the version pins. A `# renovate:` annotation above each pin tells
  Renovate its source. Change a pin in one place only.
- Run `pre-commit run --all-files` before pushing. Fix a failing hook. Do not skip it.
- Commits are signed. Use one fix or feature per commit, with a conventional-commit subject.
- The openbao molecule scenario converges only the `openbao` role. CI runs it.
