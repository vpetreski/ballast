# The stand-in with its files inside. Compose mounts the repository; a cluster has none. For kind only, it never ships.
# Built from the repository root on top of the image of skeleton/Dockerfile.
ARG BASE
FROM ${BASE}
COPY contracts/topics.toml /ballast/contracts/topics.toml
COPY contracts/gen/python /ballast/contracts/gen/python
COPY conformance/reference /ballast/conformance/reference
COPY scenario /ballast/scenario
COPY infra/identity /ballast/infra/identity
COPY skeleton/standin.py /ballast/skeleton/standin.py
USER 65532:65532
