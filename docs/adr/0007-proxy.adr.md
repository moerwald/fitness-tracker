# ADR 0007: Traefik in front of the app

- **Status:** Superseded by [0008](0008-tailscale.adr.md)
- **Date:** 2027-01-01

## Context

On the rented server (ADR 0003), something in front of the app has to handle HTTPS with a certificate that renews itself, and has to limit the size and the number of requests. The app itself does none of this.

## Decision

- Traefik runs as a second container next to the app. It is the only one that the internet can reach.
- It is configured with files in the repository. It gets no access to Docker.
- The certificate comes from Let's Encrypt.
- The setup for the server is a file of its own next to `compose.yaml`. The own computer runs the app without a proxy, as before.

## Alternatives

- **Caddy:** the simplest configuration and also automatic HTTPS. But limiting the number of requests needs a module that is not part of Caddy, so we would have to build and update our own version.
- **nginx:** can limit requests, but needs an extra module or a second program for the certificates.
- **No proxy, HTTPS in the app:** no limits, and we would have to renew the certificates ourselves.

## Consequences

- No own build of the proxy. Dependabot updates it like the other images.
- The configuration is longer than with Caddy.
- The app trusts the proxy's information about HTTPS, and nobody else's.
