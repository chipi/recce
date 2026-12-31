# Security

## Report a vulnerability

Report it privately through GitHub: open this repository's **Security** tab and press
**Report a vulnerability**. If the button is not there, open an issue that asks for a private
channel and says nothing about the fault itself.

Say which version or commit you use, on which system, how to make it happen and what someone
gains by it. Do not attach photographs, tokens or keys that you would not hand to a stranger.

Recce is a one-person project. Answers come when they come, and no response time is promised.

## Versions that get fixes

The newest release only: 0.2.x today. Older releases get no fixes.

## What Recce is built for

Recce runs on your own computers. The Studio and the Recce server are meant for a private
network: your own computer, your home network or your tailnet.

- The Studio and the server listen on `127.0.0.1` unless you give them another address. There
  they can serve plain HTTP.
- On a network address, the Studio serves HTTPS with a certificate it makes, and the phone pins
  its key. A new server serves HTTPS too, and the Studio and the render nodes pin its key.
  `--no-tls` turns this off, and then nothing protects the traffic. A server that already has
  pairings and no certificate stays on plain HTTP until you run `recon server tls --enable`.
- The Studio's API asks for a token on every request except the health check, pairing and
  sign-in. Each client of a server has a token of its own.
- A share link is made to be opened by others: anyone who has it and can reach the server, with a
  password if you set one. The server serves it on the same port and certificate as the rest of
  the server, so giving a server a public address exposes more than the links.
- The desktop app downloads OpenMVS and Brush only when you ask, from their makers' release
  pages, in fixed versions, and checks each file's SHA-256 before it unpacks it. A render node
  you add takes its build from your Studio.

Details: [run a server](docs/reference/run-a-server.md), [install](docs/guide/install.md),
[the iPhone app](docs/guide/phone.md), [share and export](docs/guide/share-and-export.md) and the
[contracts in RC-TA](docs/adr/RC-TA.md#contracts).

## What is not claimed

- The repository records no security review by an outside party.
- Recce is not presented as safe to expose to the internet.
- **The desktop app is not signed** ([release notes](docs/releases/0.2.md)).
- OpenMVS and Brush run as you, with your files and the network, and they read photographs from
  whoever added them to a project. A checksum shows that the file is the one Recce was tested
  with, not that it has no faults
  ([ADR-0044](docs/adr/ADR-0044-two-programs-are-fetched-from-their-makers.md)).
- An agent login limits what an agent does with its token. It does not contain a program that
  runs commands as you on the Studio's computer ([your own agent](docs/guide/agents.md)).
