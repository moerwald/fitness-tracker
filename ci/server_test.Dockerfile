# A throwaway server for ci/server_test.py: a real Ubuntu LTS with the real sshd.
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd
RUN apt-get update -q \
    && apt-get install -y -q --no-install-recommends \
        git openssh-client openssh-server python3 unattended-upgrades
