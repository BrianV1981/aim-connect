import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

function demoManifestPlugin(defaultDemoOutDir) {
  let activeOutDir = defaultDemoOutDir;
  return {
    name: 'aim-demo-static-sync',
    configResolved(resolved) {
      if (resolved?.build?.outDir) {
        activeOutDir = path.resolve(resolved.root || __dirname, resolved.build.outDir);
      }
    },
    buildStart() {
      const assetsDir = path.join(activeOutDir, 'assets');
      if (fs.existsSync(assetsDir)) {
        fs.rmSync(assetsDir, { recursive: true, force: true });
      }
    },
    closeBundle() {
      fs.mkdirSync(activeOutDir, { recursive: true });
      const manifestPath = path.join(activeOutDir, 'manifest.json');
      const demoManifest = {
        name: 'AIM Connect — Interactive Showcase',
        short_name: 'AIM Connect',
        description: 'Interactive AI Fleet Cockpit & Co-Pilot Browser Showcase',
        start_url: './',
        scope: './',
        display: 'standalone',
        display_override: ['window-controls-overlay', 'standalone'],
        background_color: '#050505',
        theme_color: '#050505',
        icons: [
          {
            src: './icon.svg',
            sizes: '192x192 512x512',
            type: 'image/svg+xml',
            purpose: 'any',
          },
        ],
      };
      fs.writeFileSync(manifestPath, JSON.stringify(demoManifest, null, 2) + '\n', 'utf8');
    },
  };
}

export default defineConfig(({ mode }) => {
  const isDemo = mode === 'demo';
  const demoOutDir = path.resolve(__dirname, '../docs/demo');

  return {
    base: isDemo ? './' : '/',
    plugins: isDemo ? [react(), demoManifestPlugin(demoOutDir)] : [react()],
    resolve: isDemo
      ? {
          alias: [
            {
              find: '@monaco-editor/react',
              replacement: path.resolve(__dirname, 'src/demo/MonacoDemoLightweight.jsx'),
            },
            {
              find: /.*\/monacoSetup(\.js)?$/,
              replacement: path.resolve(__dirname, 'src/demo/monacoSetupDemo.js'),
            },
          ],
        }
      : undefined,
    build: isDemo
      ? {
          outDir: demoOutDir,
          emptyOutDir: false,
          rollupOptions: {
            output: {
              entryFileNames: 'assets/demo-app.js',
              chunkFileNames: 'assets/demo-[name].js',
              assetFileNames: 'assets/demo-[name][extname]',
            },
          },
        }
      : undefined,
    server: {
      allowedHosts: true,
      proxy: {
        '/ws': {
          target: 'ws://127.0.0.1:8000',
          ws: true,
        },
        '/api': {
          target: 'http://127.0.0.1:8000',
        },
      },
    },
  };
});
