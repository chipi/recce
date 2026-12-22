import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  // In dev, /api goes to the mock (npm run mock) or to a real Studio service (STUDIO_PROXY).
  const target = loadEnv(mode, '.', 'STUDIO_').STUDIO_PROXY ?? 'http://127.0.0.1:8787';
  return {
    plugins: [
      sveltekit({
        // Project ids are runtime data, so one SPA fallback page serves every route.
        adapter: adapter({ pages: 'build', assets: 'build', fallback: 'index.html', strict: false })
      })
    ],
    server: { proxy: { '/api': { target, changeOrigin: true } } }
  };
});
