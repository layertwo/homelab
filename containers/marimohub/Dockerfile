# renovate: datasource=docker depName=ghcr.io/marimo-team/marimohub
FROM ghcr.io/marimo-team/marimohub:0.7.8@sha256:6cb107e5731a2772579a38ebff3fc02099af15039f33e047eb441e6d9efe862b

# The published server loads this package dynamically but omits it from the runtime image.
RUN npm install --prefix /app --no-save --omit=dev @kubernetes/client-node@1.4.0 \
    && node -e "require('@kubernetes/client-node')" \
    && npm cache clean --force
