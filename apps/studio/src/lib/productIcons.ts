// One picture for each product and each stage that makes one, wherever the Studio names it. The
// pictures themselves are in ProductIcon.svelte: node cannot load them in a test.

export type Picture = 'cube' | 'cubeFocus' | 'mountains' | 'sparkle' | 'points' | 'camera' | 'sheet' | 'plain' | StepPicture;
/** The steps of a workflow that make no product. */
type StepPicture = 'photos' | 'film' | 'phone' | 'develop' | 'frames' | 'light' | 'live' | 'ruler' | 'range' | 'share' | 'print';

const PICTURES: Record<string, Picture> = {
  // A pass's product steps, and the phone's product ids.
  fused: 'cube',
  textured: 'cubeFocus',
  dense: 'mountains',
  splat: 'sparkle',
  // The datasheet's product kinds; `cameras` and `datasheet` are what the other two stages make.
  mesh: 'cube',
  mesh_ply: 'cube',
  mesh_textured: 'cubeFocus',
  mesh_dense: 'mountains',
  points: 'points',
  cameras: 'camera',
  datasheet: 'sheet',
  // Stages.
  'mesh/tsdf': 'cube',
  'mesh/textured': 'cubeFocus',
  'sfm/colmap': 'camera',
  'mesh/openmvs': 'mountains',
  'splat/brush': 'sparkle',
  'datasheet/full': 'sheet',
  // A workflow's steps that no stage runs, by their id.
  photos: 'photos',
  video: 'film',
  phone: 'phone',
  develop: 'develop',
  frames: 'frames',
  groups: 'light',
  preview: 'live',
  scale: 'ruler',
  range: 'range',
  share: 'share',
  print: 'print'
};

export const pictureOf = (name: string): Picture => (Object.hasOwn(PICTURES, name) ? PICTURES[name] : 'plain');
