#
# test fixture
#
path "secret/data/apps/jarvis" {
  capabilities = ["read"]
}
path "secret/data/apps/jarvis-gw" {
  capabilities = ["read"]
}
path "ext-slack/data/jarvis/main/rw" {
  capabilities = ["read"]
}
path "ext-slack/metadata/jarvis/main/rw" {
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
path "int/data/homeassistant/mcp/rw" {
  capabilities = ["read"]
}
path "int/metadata/homeassistant/mcp/rw" {
  capabilities = ["read"]
}
path "int/data/bambuddy/mcp/rw" {
  capabilities = ["read"]
}
path "int/metadata/bambuddy/mcp/rw" {
  capabilities = ["read"]
}

# jarvis Slack tokens, refreshed hourly by OAuthapp (openbao_oauthapp_slack_apps).
path "oauthapp/creds/slack-jarvis-bot" {
  capabilities = ["read"]
}
path "oauthapp/creds/slack-jarvis-app" {
  capabilities = ["read"]
}
