// The parts of @mkkellogg/gaussian-splats-3d (MIT, no types of its own) the scene uses.
declare module '@mkkellogg/gaussian-splats-3d' {
  import type { Object3D } from 'three';
  export const SceneFormat: { Ply: number; Splat: number; KSplat: number };
  export class DropInViewer extends Object3D {
    constructor(options?: { gpuAcceleratedSort?: boolean; sharedMemoryForWorkers?: boolean });
    addSplatScene(path: string, options?: { format?: number; showLoadingUI?: boolean; progressiveLoad?: boolean }): Promise<void>;
    dispose(): Promise<void>;
  }
}
