// Chromium switches that let another program drive the signed-in window; no fuse covers them.
const SWITCHES = ['remote-debugging-port', 'remote-debugging-pipe', 'remote-allow-origins'];

// The first such switch in a command line, as `--name`, else null. `hasSwitch` is Chromium's own
// reading of it; the arguments are looked at too, in every form Chromium or a person writes one.
export function debuggingSwitch(argv, hasSwitch = () => false) {
  const given = new Set(argv.map((a) => /^--?([^=\s]+)/.exec(a)?.[1].toLowerCase()));
  const found = SWITCHES.find((name) => given.has(name) || hasSwitch(name));
  return found ? `--${found}` : null;
}
