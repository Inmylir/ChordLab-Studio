import {defineConfig} from 'vite';

export default defineConfig({
  server: {port: 5173, strictPort: true, proxy: {'/api': process.env.CHORDLAB_API || 'http://127.0.0.1:8765'}},
});
