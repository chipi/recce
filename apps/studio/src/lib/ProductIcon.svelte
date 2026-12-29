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
  import Images from 'phosphor-svelte/lib/ImagesIcon';
  import FilmReel from 'phosphor-svelte/lib/FilmReelIcon';
  import DeviceMobileCamera from 'phosphor-svelte/lib/DeviceMobileCameraIcon';
  import Faders from 'phosphor-svelte/lib/FadersIcon';
  import FilmStrip from 'phosphor-svelte/lib/FilmStripIcon';
  import Sun from 'phosphor-svelte/lib/SunIcon';
  import Broadcast from 'phosphor-svelte/lib/BroadcastIcon';
  import Ruler from 'phosphor-svelte/lib/RulerIcon';
  import Drop from 'phosphor-svelte/lib/DropIcon';
  import ShareNetwork from 'phosphor-svelte/lib/ShareNetworkIcon';
  import Printer from 'phosphor-svelte/lib/PrinterIcon';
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
    plain: Package,
    photos: Images,
    film: FilmReel,
    phone: DeviceMobileCamera,
    develop: Faders,
    frames: FilmStrip,
    light: Sun,
    live: Broadcast,
    ruler: Ruler,
    range: Drop,
    share: ShareNetwork,
    print: Printer
  };
</script>

<Icon of={OF[pictureOf(name)]} {size} {on} />
