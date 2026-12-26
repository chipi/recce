import net from 'node:net';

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
