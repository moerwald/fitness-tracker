# Where ci/update_test.py runs the scripts of a server: the server of
# ci/server_test.Dockerfile (Ubuntu 24.04) with the docker command, which talks to
# the Docker of the computer. Updated by hand.
ARG BASE=server-test-noble
FROM docker:29-cli@sha256:cc8dfc3346c62e18fef4a763004e6a4a09edbe23c2796b5a531bc416fea27439 AS cli
FROM ${BASE}
COPY --from=cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=cli /usr/local/libexec/docker/cli-plugins /usr/local/libexec/docker/cli-plugins
