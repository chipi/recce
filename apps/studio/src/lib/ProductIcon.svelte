<script lang="ts">
  import Icon from './Icon.svelte';
  import Cube from 'phosphor-svelte/lib/CubeIcon';
  import CubeFocus from 'phosphor-svelte/lib/CubeFocusIcon';
  import Mountains from 'phosphor-svelte/lib/MountainsIcon';
  import Sparkle from 'phosphor-svelte/lib/SparkleIcon';
  import DotsNine from 'phosphor-svelte/lib/DotsNineIcon';
  import VideoCamera from 'phosphor-svelte/lib/VideoCameraIcon';
  import FileText from 'phosphor-svelte/lib/FileTextIcon';
  import Package from 'phosphor-svelte/lib/PackageIcon';
  import { pictureOf, type Picture } from './productIcons.ts';

  /** `name`: a product step, a product kind or a stage. */
  let { name, size = 16, on = false }: { name: string; size?: number; on?: boolean } = $props();
  const OF: Record<Picture, typeof Cube> = {
    cube: Cube,
    cubeFocus: CubeFocus,
    mountains: Mountains,
    sparkle: Sparkle,
    points: DotsNine,
    camera: VideoCamera,
    sheet: FileText,
    plain: Package
  };
</script>

<Icon of={OF[pictureOf(name)]} {size} {on} />
