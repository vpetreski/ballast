# Every tool and every Terraform provider the checks need, at the versions the lock files name.
# The checks then run in this image without a network and without a home directory: they cannot reach a cloud or find a credential.
FROM alpine/helm:4.3.3@sha256:7a67b35df96f2ebc295072d4748a82853224c8ea70eed5aaddc107482d0589ba AS helm
FROM openpolicyagent/opa:1.23.3-static@sha256:897ef5d4b6620fdefbf24cc2bcb82d1fddc66d0f89235f4ca723710b722323a2 AS opa
FROM openpolicyagent/conftest:v0.71.1@sha256:0e77cdf7c1fcde035f3c579e4aaa6664ee2a8be5777eaa9af9f520cdd02280c0 AS conftest

FROM hashicorp/terraform:1.17.3@sha256:6d6999dfef9c3b8c2e2b34bd13cd8c5f856b17565933d505c62add4893891a0f
RUN apk add --no-cache bash jq python3 py3-yaml
COPY --from=helm /usr/bin/helm /usr/local/bin/
COPY --from=opa /opa /usr/local/bin/
COPY --from=conftest /usr/local/bin/conftest /usr/local/bin/

COPY cloud/aws/versions.tf cloud/aws/.terraform.lock.hcl /locked/aws/
COPY cloud/azure/versions.tf cloud/azure/.terraform.lock.hcl /locked/azure/
COPY cloud/gcp/versions.tf cloud/gcp/.terraform.lock.hcl /locked/gcp/
RUN mkdir /providers && for cloud in aws azure gcp; do \
      TF_PLUGIN_CACHE_DIR=/providers TF_DATA_DIR=/tmp/init terraform -chdir=/locked/$cloud init -backend=false -lockfile=readonly || exit 1; \
      rm -r /tmp/init; \
    done
RUN printf 'provider_installation {\n  filesystem_mirror { path = "/providers" }\n}\n' >/etc/terraformrc
ENV TF_CLI_CONFIG_FILE=/etc/terraformrc CHECKPOINT_DISABLE=1 TF_IN_AUTOMATION=1
ENTRYPOINT ["bash"]
