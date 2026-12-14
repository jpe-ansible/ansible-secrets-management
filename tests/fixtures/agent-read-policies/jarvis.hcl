#
# test fixture
#
path "secret/data/apps/jarvis" {
  capabilities = ["read"]
}
path "secrets-external/data/slack/jarvis/rw" {
  capabilities = ["read"]
}
path "secrets-external/metadata/slack/jarvis/rw" {
  capabilities = ["read"]
}
path "int/data/nautobot/main/ro" {
  capabilities = ["read"]
}
path "int/metadata/nautobot/main/ro" {
  capabilities = ["read"]
}
path "int/data/homebox/main/ro" {
  capabilities = ["read"]
}
path "int/metadata/homebox/main/ro" {
  capabilities = ["read"]
}
path "ext-smarthome/data/bambu/main/rw" {
  capabilities = ["read"]
}
path "ext-smarthome/metadata/bambu/main/rw" {
  capabilities = ["read"]
}

# jarvis Slack tokens, refreshed hourly by OAuthapp (openbao_oauthapp_slack_apps).
path "oauthapp/creds/slack-jarvis-bot" {
  capabilities = ["read"]
}
path "oauthapp/creds/slack-jarvis-app" {
  capabilities = ["read"]
}
