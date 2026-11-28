# oidc-saml-bridge

Bridges Pocket ID (OIDC) to AWS IAM Identity Center (SAML). Served at `aws-sso.layertwo.dev`.

## Setup

**1. Generate the SAML signing certificate**

```sh
openssl genrsa -out saml.key 2048
openssl req -new -x509 -key saml.key -out saml.crt -days 365 -sha256 \
  -subj "/CN=aws-sso.layertwo.dev"
```

**2. Create the OIDC client `aws-sso-bridge` in Pocket ID**

- Redirect URI: `https://aws-sso.layertwo.dev/callback`
- Scopes: `openid`, `profile`, `email`, `groups`

**3. Generate the Flask secret key**

```sh
python3 -c "import secrets; print(secrets.token_hex(32))"
```

**4. Fill in `secrets-saml-bridge.sops.yml`**

Keys: `SECRET_KEY`, `BRIDGE_URL`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`,
`OIDC_REDIRECT_URI`, `OIDC_SCOPES`, `SAML_ENTITY_ID`, `SAML_AUDIENCE`, `SAML_ACS_URL`, `DEBUG`.

```sh
sops -e -i clusters/home/apps/security/pocket-id/saml-bridge/secrets-saml-bridge.sops.yml
```
