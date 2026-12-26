declare global {
  namespace App {}

  interface Window {
    /** The desktop app's bridge (apps/desktop/preload.cjs); absent in a browser. */
    recceDesktop?: {
      /** No argument reads the switch; true or false changes it and restarts the service. */
      phones(on?: boolean): Promise<{ on: boolean; listening: boolean; problem: string | null }>;
    };
  }
}
export {};
