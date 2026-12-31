// What ships inside the built pages, with its licence (the Licences page). A test holds it to
// package.json.

export interface Licence {
  /** The npm package the code or the font comes from. */
  from: string;
  name: string;
  licence: string;
  href: string;
}

const MIT = (from: string, name: string, file: string): Licence => ({ from, name, licence: 'MIT', href: `/licenses/${file}-MIT.txt` });
const OFL = (face: string): Licence => ({
  from: `@fontsource/ibm-plex-${face}`,
  name: `IBM Plex ${face[0].toUpperCase()}${face.slice(1)}`,
  licence: 'SIL Open Font License 1.1',
  href: `/licenses/IBM-Plex-${face}-OFL-1.1.txt`
});

export const LICENCES: Licence[] = [
  OFL('sans'),
  OFL('mono'),
  OFL('serif'),
  MIT('phosphor-svelte', 'Phosphor icons (phosphor-svelte)', 'phosphor-svelte'),
  MIT('three', 'three.js', 'three'),
  MIT('@mkkellogg/gaussian-splats-3d', 'GaussianSplats3D', 'gaussian-splats-3d'),
  MIT('svelte', 'Svelte', 'svelte'),
  MIT('@sveltejs/kit', 'SvelteKit', 'sveltekit'),
  MIT('devalue', 'devalue', 'devalue')
];

/** Development dependencies of package.json (and theirs) whose code the build takes in. */
export const BUNDLED_DEV = ['@mkkellogg/gaussian-splats-3d', 'svelte', '@sveltejs/kit', 'devalue'];
