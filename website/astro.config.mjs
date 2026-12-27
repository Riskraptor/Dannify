// @ts-check
import { defineConfig, passthroughImageService } from 'astro/config';
import vercel from '@astrojs/vercel';
import vue from '@astrojs/vue';

// Static pages everywhere; only /r/[code] (room links) renders on demand, so
// link previews in chats show the room. See README.md.
export default defineConfig({
  site: 'https://dannify-app.vercel.app',
  output: 'static',
  adapter: vercel(),
  integrations: [vue()],
  trailingSlash: 'ignore',
  build: { format: 'directory', inlineStylesheets: 'auto' },
  prefetch: { prefetchAll: true, defaultStrategy: 'hover' },
  server: { port: 8860, host: '127.0.0.1' },
  // Pictures are already sized WebP; no image service (keeps sharp out of the function).
  image: { service: passthroughImageService() },
  devToolbar: { enabled: false },
});
