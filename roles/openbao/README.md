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

## Secret layout and key names

Zone secrets use `<mount>/<service>/<instance>/<access>`, with access one of
`ro`, `rw`, or `management`. The `management` access level is admin-only and
is never granted to agents. Agent roster grants declare `mount`, `service`,
`instance` (default `main`), and `access` (`ro`, `rw`, or `self`); the policy
derives the path. Service and instance names match `^[a-z0-9][a-z0-9-]*$`.

Keys use UPPER_SNAKE names in the form `{SERVICE}_{FIELD}`. `SERVICE` is the
service segment upper-cased with dashes replaced by underscores. `FIELD` is
one of `API_KEY`, `TOKEN`, `USERNAME`, `PASSWORD`, `URL`, `HOST`, `PORT`,
`SERIAL`, `ACCESS_KEY`, `CLIENT_ID`, `CLIENT_SECRET`, or `WEBHOOK_URL`.
For example, service `bambu` uses `BAMBU_ACCESS_KEY`.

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

The `claude-session` set names exactly one public repository, set by
`openbao_github_agents_claude_session_owner` and
`openbao_github_agents_claude_session_repositories`. An identity that reads the
set gets a token for that repository only: `contents` and `pull_requests` write.
The role omits the set unless one repository and the owner's installation ID are
configured, and refuses a repository that is not in the owner's public list.

## Splunk secrets engine plugin

`openbao_splunk_engine_enabled` (default `false`) stages, registers, enables,
and tunes the external [vault-plugin-splunk](https://github.com/splunk/vault-plugin-splunk)
secrets engine on every Raft member, mounting it at `openbao_splunk_mount`
(default `splunk`). The role follows the same lifecycle it applies to the AWS,
Azure, GitHub, and OAuthapp plugins: the pinned release
(`openbao_splunk_plugin_version`, `openbao_splunk_plugin_tarball_sha256`) is
downloaded to the controller, verified against the published SHA-256, extracted
into `openbao_plugin_dir`, and installed as an immutable versioned command that
the plugin catalog registers by that SHA-256.

The release publishes an unsigned checksum file only, so the pinned digest is
an integrity control, not signature verification. Treat a version bump as a
reviewed supply-chain event: change the version and refresh the digest
together, both in `defaults/main/02c-splunk-engine.yml`.

The role mounts the engine only. Splunk connections, roles, and credentials
are environment data for the consuming playbook; they are read from outside
this repository and never declared in role defaults or policy templates.
