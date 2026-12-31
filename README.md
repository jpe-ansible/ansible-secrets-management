# ansible-secrets-management

Ansible collection `dryvist.secrets_management` for OpenBao server install and Raft cluster
bootstrap, AppRole and policy sync, secret rotation, TOTP and admin-group bootstrap, the
Authelia role, and the OpenBao voter-health role.

[![CI Gate][ci-badge]][ci-workflow] [![License: Apache-2.0][license-badge]][license]

## Installation

`requirements.yml` lists the collection dependencies. The `openbao` role consumes the
`agent_callers` and `llm_router_key_catalog` roles from the `dryvist.homelab` collection,
following its v5 major tag. Each agent-tier reader, with its AppRole and grants, comes from a
row of the `agent_callers_app_logins` list that `agent_callers` publishes, so a new app login needs no
change here. The `authelia` role seeds its service secrets through the shared
`dryvist.homelab.openbao_secrets` role from the same collection.

Internal CA trust anchors live on the isolated `int-cert` KV v2 mount, with one exact-leaf reader policy per consumer.

```sh
ansible-galaxy install -r requirements.yml --force
```

## Usage

Consume a role by its fully qualified name, for example `dryvist.secrets_management.openbao`.
Each role's README and defaults files list the inputs that the role reads.

## KV value rotation

The rotator reads private JSON rows from `OPENBAO_KV_ROTATION_TARGETS`. A row has `name`,
`mount`, `path`, and `field`; `generate` is `{kind: random, length, prefix?}` or
`{kind: vendor_roll, url, method, headers, body?, value_from, admin_credential}`; `push` is
`{kind: none}`, `{kind: semaphore, project_id, template_id, extra_args?}`, or
`{kind: terrakube, organization_id, workspace_id}`, or a list of the last two kinds when
several consumers need the value. `probe` supplies `url`, `method`,
`headers`, optional `basic_auth_username`, optional `body`, and `expect_status`;
`invalidate` is `none`, a Semaphore job with the keys of a `semaphore` push, or an HTTP request
with `url`, `method`, `headers`, optional `body`, and `expect_status`. `old_dead_status`
lists HTTP statuses that prove the old value is dead. Credential references use
`{mount, path, field}` objects. Secret placeholders in request URLs require row key
`secret_in_url: true`; substitutions are URL-encoded. When an invalidation is used with
`push: {kind: none}`, set `push.consumer_reads_openbao: true` to confirm that consumers read
the leaf from OpenBao at use time. Keep row data and values out of this public collection.
Setting `basic_auth_username` sends both probe values through HTTP basic
authentication.
By default, rows rotate when their leaf is at least `openbao_rotation_target_days` old. Use
`-e rotate_kv_targets=svc-a` to force named rows, or `-e rotate_kv_targets=all` to force every
row in one run.
An optional `group` row field matches a lower-case group name. Grouped rows rotate only when
`rotate_kv_groups` names their group; it accepts a list or comma-separated text and defaults to
empty. Scheduled runs pass no groups, so grouped rows stay untouched unless a run selects them.
Ungrouped rows rotate only when `rotate_kv_groups` is empty.

A run writes every due selected row before starting consumer pushes. It starts one push for each
distinct configuration: project, template, and arguments for Semaphore, or organization and workspace
for Terrakube. The first pushes of all rows run first, then the second ones; a push that several rows
share runs at its last place. After a failed push, the later pushes of its rows do not start. The run
then probes each row's new value, invalidates the old value when configured, and checks the old value's
death when configured. A non-empty `old_dead_status` works with
`invalidate.kind: none` when Semaphore or Terrakube completes the consumer push, because that push
retires the old value. A `push.kind: none` row cannot use this rule.

## Consumer inputs

The roles read these names from the consuming playbook, inventory, or environment:

- Inventory groups `openbao_group` and `traefik_group`.
- `tofu_data`, a mapping with the keys `domain`, `ingress_vip`, and `constants`
  (`service_ports`, `ai_log_routing`).
- `ingress_domain`.
- The `PROXMOX_SUBDOMAIN` environment variable.
- `bao_apps_secrets`, a keyed secret map.
- `bao_postgres_backup_s3_secrets`, a keyed secret map.

## Roles

| Role | Purpose |
| --- | --- |
| `openbao` | Installs and configures an OpenBao Raft cluster member, then provisions the KV mount, secret hierarchy, policies, and AppRoles. |
| `authelia` | Configures the Authelia SSO provider and seeds its service secrets into OpenBao. |
| `openbao_voter_health` | Samples each Raft voter's health endpoints and sends one event per voter per cycle. |

## Layout

The collection root is the repository root: `galaxy.yml`, `roles/`, `playbooks/`,
`molecule/`, and `tests/` sit at the top level.

## Checks

- `pre-commit run --all-files` runs ansible-lint (production profile), yamllint,
  markdownlint, and gitleaks.
- `molecule test -s openbao` runs the openbao scenario in a privileged Debian container.
  CI runs it.
- `molecule test -s openbao_voter_health` converges only the openbao_voter_health role in the
  same container and checks its timer. CI runs it.
- `pytest` runs the test modules under `tests/`.
- `ansible-playbook -e render_tmp=<dir> tests/template_render/verify/<file>.yml` runs one
  template-render check.

## Releases

release-please (simple type) maintains `CHANGELOG.md`. `VERSION` and the `version` key in
`galaxy.yml` move together; the `x-release-please-version` marker on that line lets
release-please update it.

## Contributing

Open a pull request against `develop`. Run `pre-commit run --all-files` before pushing.

## License

Apache-2.0. See [LICENSE][license].

---

[docs.jacobpevans.com](https://docs.jacobpevans.com)

[ci-badge]: https://github.com/jpe-ansible/ansible-secrets-management/actions/workflows/ci-gate.yml/badge.svg
[ci-workflow]: https://github.com/jpe-ansible/ansible-secrets-management/actions/workflows/ci-gate.yml
[license-badge]: https://img.shields.io/badge/license-Apache--2.0-blue.svg
[license]: LICENSE
