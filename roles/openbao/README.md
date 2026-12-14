# openbao

The role installs [OpenBao](https://openbao.org/) as a native binary on Debian,
runs it as a Raft HA cluster with static-key auto-unseal, initializes the
cluster on its bootstrap host, and converges the declared policies, AppRoles
and secrets-engine configuration.

## Installation

The role ships in this collection under `roles/openbao/`. Reference it from a
play that targets `openbao_group`:

```yaml
- hosts: openbao_group
  become: true
  roles:
    - role: openbao
```

## Usage

```sh
ansible-playbook playbooks/site.yml --tags openbao
```

[Installation and usage](docs/installation-and-usage.md) lists the inputs,
tags, selective runs, restart order, and first-run behavior.

Org-secrets and org-variables sets find installations by org name; adding an org to these sets requires one catalog entry.

## GitHub agents sandbox token sets

The `github-agents` mount keeps the existing `public-read` and `public-write`
sets scoped to `dryvist`. It also creates `public-read-<owner>` and
`public-write-<owner>` sets for each configured owner in this map:
`dryvist`, `JacobPEvans`, `JacobPEvans-ai`, `jpe-ansible`, `jpe-nix`,
`jpe-opentofu`, `jpe-siem-observability`, `jpe-openbao-plugin-secrets`,
`jpe-splunk`, and `jpe-cribl`.

Each installation ID comes from the platform env document key
`OPENBAO_GITHUB_AGENTS_<OWNER>_INSTALLATION_ID`, with the owner upper-cased and
hyphens changed to underscores. An absent or empty key skips that owner's
suffixed sets and prints a debug line.

A person installs the GitHub App in each owner and selects its repositories in
GitHub. During converge, the role resolves that owner's public repository list.
