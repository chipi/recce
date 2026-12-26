// What the packaged app may be started with. A Chromium switch can make it run another program as
// its own child (`--gpu-launcher`), drop its sandbox or open it to a debugger, and that program then
// has the app's privacy grants. So no switch is taken at all: an allow list, not a list of the
// known bad ones. Only the main process runs this; Chromium starts its helpers with its own.

// The process serial number older macOS launches add.
const EXPECTED = [/^-psn_\d+(_\d+)?$/];

// Electron's own variable for `--no-sandbox`. Node's variables are switched off by the fuses.
const VARIABLES = ['ELECTRON_DISABLE_SANDBOX'];

// What the packaged app does not start with, by name, else null.
export function refusedStart(argv, env = {}) {
  const extra = argv.slice(1).find((a) => !EXPECTED.some((expected) => expected.test(a)));
  if (extra !== undefined) return extra.split('=')[0].slice(0, 60);
  return VARIABLES.find((name) => env[name] !== undefined) ?? null;
}
