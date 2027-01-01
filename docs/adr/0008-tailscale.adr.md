# ADR 0008: Private access through Tailscale

- **Status:** Proposed (replaces ADR 0007 when accepted)
- **Date:** 2027-01-01

## Context

ADR 0003 puts the app on a rented server that is public, and ADR 0007 puts a proxy in front of it. But only one person uses the app, on their own devices, and the data is private. Nobody else needs to reach it.

## Decision

- The server stays a small rented one (ADR 0003), but it is not public. It is part of a private network of Tailscale, together with the phone and the computer of the user.
- Tailscale is installed on the server itself, not in a container, because SSH goes through it too.
- Tailscale also does the HTTPS: it passes requests for the address of the server to the app. The app listens only on the server itself, with the same `compose.yaml` as on the own computer.
- The firewall lets nothing in from the internet.
- The login with a password (ADR 0006) stays, as a second wall.

## Alternatives

- **Public server with Traefik (ADR 0007):** works on every device without a VPN. But strangers reach the login, and the proxy, its limits and a domain need care.
- **Computer at home with Tailscale:** no monthly cost, but the app depends on the power, the internet and the hardware at home.
- **WireGuard without Tailscale:** no other company, but an open port, and keys that we manage ourselves.

## Consequences

- An error in the login or in the app cannot be used by strangers.
- The phone needs the VPN to open the app, and can run only one VPN at a time.
- The app depends on Tailscale. Whoever gets into the account for Tailscale can reach the login of the app and SSH, but still needs the password or the key.
- The address of the server is listed in the public register of certificates, but only the own devices can open it. Its name must say nothing private.
- A public address can be added later without changing the app.
