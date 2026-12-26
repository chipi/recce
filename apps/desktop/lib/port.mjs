import net from 'node:net';

// The port a paired phone keeps, and `recon studio`'s own.
export const PHONE_PORT = 8710;
export const PHONE_PORT_TAKEN = `Phones stay off: another program is using port ${PHONE_PORT}, which phones connect to. Close that program, then switch phones on again.`;

const listen = (port) =>
  new Promise((resolve) => {
    const server = net.createServer();
    server.once('error', () => resolve(null));
    server.listen(port, '127.0.0.1', () => {
      const got = server.address().port;
      server.close(() => resolve(got));
    });
  });

export async function canBind(port) {
  return (await listen(port)) !== null;
}

export async function osPort() {
  const port = await listen(0);
  if (port === null) throw new Error('no free port on 127.0.0.1');
  return port;
}

// The port is part of the page's origin: a new one each start loses what the page stored.
export async function choosePort(remembered) {
  const usable = Number.isInteger(remembered) && remembered >= 1024 && remembered <= 65535;
  return usable && (await canBind(remembered)) ? remembered : osPort();
}

// Where the service serves phones: the outward addresses, never loopback.
export const addressesOf = (interfaces) =>
  Object.values(interfaces)
    .flat()
    .filter((a) => a.family === 'IPv4' && !a.internal)
    .map((a) => a.address);

const answers = (host, port) =>
  new Promise((resolve) => {
    const socket = net.connect({ host, port });
    const done = (got) => {
      socket.destroy();
      resolve(got);
    };
    socket.setTimeout(500, () => done(false));
    socket.once('connect', () => done(true));
    socket.once('error', () => done(false));
  });

// Asked by connecting: listening on the network to find out would raise the firewall's question.
export async function isTaken(port, addresses) {
  const found = await Promise.all(addresses.map((host) => answers(host, port)));
  return found.includes(true);
}
