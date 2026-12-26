#
# test fixture
#
path "github-pepper/token/pepper-vault-read" {
  capabilities = ["create", "update"]
}

path "secrets-external/data/slack/pepper/rw" {
  capabilities = ["read"]
}
path "secrets-external/metadata/slack/pepper/rw" {
  capabilities = ["read"]
}
path "secret/data/apps/pepper" {
  capabilities = ["read"]
}
path "secret/data/apps/pepper-gw" {
  capabilities = ["read"]
}

# pepper Slack tokens, refreshed hourly by OAuthapp (openbao_oauthapp_slack_apps).
path "oauthapp/creds/slack-pepper-bot" {
  capabilities = ["read"]
}
path "oauthapp/creds/slack-pepper-app" {
  capabilities = ["read"]
}
