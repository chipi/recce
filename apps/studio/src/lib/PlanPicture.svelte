<script lang="ts">
  // A photograph stood upright, with a circle where the place is.
  import type { Picture } from './nextPass.ts';
  import { drawUpright } from './planPicture.ts';

  let { load, turn = 0, mark = null, label }: { load: () => Promise<string | null>; turn?: number; mark?: Picture['mark']; label: string } = $props();
  let canvas = $state<HTMLCanvasElement>();
  let ready = $state(false);

  $effect(() => {
    const to = canvas;
    const [turned, at] = [turn, mark];
    let gone = false;
    ready = false;
    void load().then((url) => {
      if (!url || gone || !to) return;
      const image = new Image();
      image.onload = () => {
        if (gone) return;
        drawUpright(to, image, turned, at);
        ready = true;
      };
      image.src = url;
    });
    return () => (gone = true);
  });
</script>

<!-- A canvas that shows a photograph is an image to a screen reader. -->
<!-- svelte-ignore a11y_no_interactive_element_to_noninteractive_role -->
<canvas bind:this={canvas} class={[!ready && 'waiting']} role="img" aria-label={label}></canvas>

<style>
  canvas { display: block; max-width: 100%; max-height: 100%; width: auto; height: auto; border-radius: var(--r-2); }
  .waiting { width: 100%; aspect-ratio: 4 / 3; background: var(--bg-field); }
</style>
