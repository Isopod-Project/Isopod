# Route players by hostname with mc-router in a container of its own

Java servers each need a port. For several servers that's several forwarding rules, and players have to type a port. A Java client also sends the hostname it was given, so one listener can pass each connection to the right server (#61).

Isopod runs [mc-router](https://github.com/itzg/mc-router) for that, in a container called `isopod-hostname-proxy` next to the servers. `backend/hostname_proxy.py` writes its routes file and keeps the container as the settings say.

## Why like this

- **Its own container, not part of the backend.** Every byte players send and receive goes through it. In the backend, a busy dashboard would be lag in the game, and on host Docker a restart of Isopod would throw everyone out.
- **mc-router, not a proxy of our own.** It comes from the maker of the server images, is one small program, and knows the oddities of old clients and of Forge.
- **It reaches servers on their own published ports.** Nothing about a server changes when it gets a hostname, so it works without a restart, and turning it off leaves the port that always worked. Joining each server's Docker network would mean a new container network for every change.
- **A routes file and SIGHUP, not mc-router's Docker discovery.** Discovery needs the Docker socket, which is root on the host, in the one container that faces the internet. It also reads labels, and those only change when a server's container is made anew. mc-router's own watching of the file never removes a route.
- **Off by default.** With one server it brings nothing.

It gets the same limits as the servers' containers: no capabilities, a read-only root, another user than root, and a memory limit. The image is pinned to a tested release.

## Consequences

- Servers see the proxy's address for everyone who comes through it. A ban by IP address would hit all of them, so the docs say to ban by name. mc-router could pass the address on with the PROXY protocol, but then a server needs a setting that shuts out everyone who uses its own port, and most server types don't have it.
- The proxy's port can't be a server's. Whoever turns it on for 25565 has to move the server that has it. That server can be the one for all other addresses, so its players don't notice.
- Bedrock players can't use it: their protocol doesn't say which address was typed.
- Hostnames aren't checked against DNS. Isopod can't know whether a name that doesn't resolve here does elsewhere.
