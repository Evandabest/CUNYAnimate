import { copyFile } from 'node:fs/promises';
import { build } from 'esbuild';

const development = process.argv.includes('--development');
const mode = development ? 'development' : 'production';
const common = { bundle: true, sourcemap: development ? 'inline' : false, logLevel: 'info' };

await Promise.all([
  build({
    ...common,
    entryPoints: { main: 'src/main/index.ts', preload: 'src/preload/index.ts' },
    outdir: 'dist',
    outExtension: { '.js': '.cjs' },
    platform: 'node',
    format: 'cjs',
    external: ['electron'],
  }),
  build({
    ...common,
    entryPoints: ['src/renderer/index.tsx'],
    outfile: 'dist/renderer/index.js',
    platform: 'browser',
    minify: !development,
    define: { 'process.env.NODE_ENV': JSON.stringify(mode) },
  }),
]);

await Promise.all([
  copyFile('src/renderer/index.html', 'dist/renderer/index.html'),
  copyFile('src/renderer/styles.css', 'dist/renderer/index.css'),
  copyFile('src/renderer/fonts/libre-franklin.ttf', 'dist/renderer/libre-franklin.ttf'),
  copyFile('src/renderer/fonts/libre-franklin-OFL.txt', 'dist/renderer/libre-franklin-OFL.txt'),
]);
