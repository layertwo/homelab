# renovate: datasource=docker depName=ghcr.io/catthehacker/ubuntu
FROM ghcr.io/catthehacker/ubuntu:act-24.04@sha256:b16070ea8c32ec0059f729a9951fbfe0377db4666ffcb6958eafb6b9741c5d39

# renovate: datasource=github-releases depName=aws/aws-cli
ARG AWSCLI_VERSION=2.44.8
# renovate: datasource=github-releases depName=kubernetes/kubernetes
ARG KUBECTL_VERSION=v1.38.0
# renovate: datasource=github-releases depName=helm/helm
ARG HELM_VERSION=v3.22.2
# renovate: datasource=github-releases depName=mikefarah/yq
ARG YQ_VERSION=v4.55.1

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends unzip; \
    curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64-${AWSCLI_VERSION}.zip" -o /tmp/awscli.zip; \
    unzip -q /tmp/awscli.zip -d /tmp; \
    /tmp/aws/install; \
    curl -fsSL -o /usr/local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl"; \
    chmod +x /usr/local/bin/kubectl; \
    curl -fsSL "https://get.helm.sh/helm-${HELM_VERSION}-linux-amd64.tar.gz" | tar -xz -C /tmp; \
    mv /tmp/linux-amd64/helm /usr/local/bin/helm; \
    curl -fsSL -o /usr/local/bin/yq "https://github.com/mikefarah/yq/releases/download/${YQ_VERSION}/yq_linux_amd64"; \
    chmod +x /usr/local/bin/yq; \
    rm -rf /tmp/aws /tmp/awscli.zip /tmp/linux-amd64 /var/lib/apt/lists/*

# Fail the build rather than a job if a download or path is wrong.
RUN aws --version && kubectl version --client && helm version && yq --version
