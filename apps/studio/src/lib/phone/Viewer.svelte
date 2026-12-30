<script lang="ts">
  // The Studio's own scene with nothing around it: one finger orbits, two pan and pinch
  // (OrbitControls), a double tap fits.
  import { onMount } from 'svelte';
  import { StudioScene } from '../scene.ts';
  import { camKey } from '../model.ts';
  import { drawnPoints, passCamera, type PassCamera, type PassView } from '../pass.ts';
  import { emptyPoints } from '../reducer.ts';
  import { framing, glbBox, isDoubleTap, openFrom, plyBox, type Box, type ProductId } from './results.ts';

  // A page that draws more than a product takes the scene, and says what a double tap frames.
  let { onready, refit }: { onready?: (scene: StudioScene) => void; refit?: () => void } = $props();

  let host: HTMLElement;
  let scene: StudioScene | undefined;
  let meshPath = '';
  let box: Box | null = null;
  let shown: ProductId | 'cameras' | null = null;
  let taken: PassCamera[] = [];
  let upKnown = false;
  let viewpoint: { camera: PassCamera; up: boolean } | null = null;

  export function fit() {
    if (!scene) return;
    if (refit) return refit();
    if (!box) return scene.fit(true);
    scene.level();
    scene.viewFrom(openFrom(taken, box, upKnown));
    scene.frameSegment(...framing(box));
  }

  // The grid lies under the model, not through it.
  function measured(found: Box | null) {
    if (!found) return;
    box = found;
    scene?.setFloor(found.min[2]);
  }

  export function setViewpoint(camera: PassCamera | null | undefined, up: boolean) {
    viewpoint = camera ? { camera, up } : null;
  }

  /** The pass's cameras: what its models open from. */
  export function setCameras(cameras: PassCamera[], up: boolean) {
    taken = cameras;
    upKnown = up;
    if (scene) scene.upKnown = up;
  }

  /** A pass with nothing else to draw: its cameras and their points. */
  export function showCameras(pass: PassView) {
    if (!scene) return;
    scene.setLayers({ surface: false, cameras: true, gaps: false, points: true });
    scene.syncCameras(pass.cameras.map(passCamera), () => 0, null);
    scene.syncPoints(drawnPoints({ ...pass, own_frame: true }, emptyPoints()));
    shown = 'cameras';
    scene.fit(true);
  }

  function stand() {
    if (!scene || !viewpoint) return false;
    const cam = passCamera(viewpoint.camera);
    scene.syncCameras([cam], () => 0, null);
    return scene.viewFromPhoto(camKey(cam), viewpoint.up);
  }

  /** `from` names the file the bytes came from: the mesh in the scene is kept while it is. */
  export async function show(id: ProductId, from: string, bytes: () => Promise<ArrayBuffer>) {
    if (!scene) return;
    const was = shown;
    if (id === 'mesh') {
      await scene.setSplat(null);
      if (meshPath !== from) {
        const buf = await bytes();
        const first = !meshPath;
        if (first) await scene.setMeshGlb(buf);
        else await scene.swapMeshGlb(buf);
        meshPath = from;
        measured(glbBox(buf));
        if (first && was !== 'splat') fit();
      }
    } else {
      const buf = await bytes();
      if (!meshPath) measured(plyBox(buf));
      if (id === 'splat') await scene.setSplat(buf);
      else await scene.setCloud(buf);
    }
    shown = id;
    if (id === 'splat') {
      if (was !== 'splat' && !stand()) fit();
    } else if (was === 'splat' || (was === null && id === 'points')) fit();
  }

  onMount(() => {
    const s = new StudioScene(host);
    s.setLayers({ surface: true, cameras: false, gaps: false, points: false });
    scene = s;
    // For automated screenshots.
    (window as unknown as { recceScene?: StudioScene }).recceScene = s;
    onready?.(s);

    let last: { x: number; y: number; t: number } | null = null;
    let down: { x: number; y: number } | null = null;
    let fingers = 0;
    const start = (e: PointerEvent) => {
      fingers += 1;
      down = fingers === 1 ? { x: e.clientX, y: e.clientY } : null;
    };
    const end = (e: PointerEvent) => {
      fingers = Math.max(0, fingers - 1);
      const tapped = e.type === 'pointerup' && down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 10;
      down = null;
      if (!tapped) return;
      const now = { x: e.clientX, y: e.clientY, t: e.timeStamp };
      if (isDoubleTap(last, now)) {
        fit();
        last = null;
      } else last = now;
    };
    // The desktop's double click moves the orbit's centre instead.
    const swallow = (e: Event) => e.stopPropagation();
    host.addEventListener('pointerdown', start, true);
    host.addEventListener('pointerup', end, true);
    host.addEventListener('pointercancel', end, true);
    host.addEventListener('dblclick', swallow, true);
    return () => s.dispose();
  });
</script>

<div class="view" bind:this={host} aria-label="3D view"></div>

<style>
  .view {
    position: absolute; inset: 0; touch-action: none; -webkit-user-select: none; user-select: none; -webkit-touch-callout: none;
    background: radial-gradient(120% 90% at 50% 40%, var(--view-glow) 0%, var(--view-edge) 70%);
  }
</style>
