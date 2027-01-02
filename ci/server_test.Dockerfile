# A throwaway server for ci/server_test.py: a real Ubuntu LTS with the real sshd.
# --build-arg RELEASE=noble is 24.04, otherwise 26.04. Updated by hand.
ARG RELEASE=resolute
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS noble
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS resolute
FROM ${RELEASE}
RUN apt-get update -q \
    && apt-get install -y -q --no-install-recommends \
        age git openssh-client openssh-server python3 systemd unattended-upgrades
