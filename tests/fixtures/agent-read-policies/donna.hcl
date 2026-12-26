#
# test fixture
#
# OpenBao policy for the ai-donna AppRole — the Donna AI agent's dedicated,
# least-privilege reader. Read-only on EXACTLY its own secret; nothing else
# in the ai subtree or any other domain. Mirrors the hermes AppRole's
# isolation (see hermes-policy.hcl.j2) so the two agents share no credential.
path "secret/data/ai/donna" {
  capabilities = ["read"]
}
path "secret/metadata/ai/donna" {
  capabilities = ["read", "list"]
}
path "secrets-external/data/slack/donna/rw" {
  capabilities = ["read"]
}
path "secrets-external/metadata/slack/donna/rw" {
  capabilities = ["read"]
}
path "secret/data/apps/donna-gw" {
  capabilities = ["read"]
}

# donna Slack tokens, refreshed hourly by OAuthapp (openbao_oauthapp_slack_apps).
path "oauthapp/creds/slack-donna-bot" {
  capabilities = ["read"]
}
path "oauthapp/creds/slack-donna-app" {
  capabilities = ["read"]
}
