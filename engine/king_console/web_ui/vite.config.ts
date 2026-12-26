/**
 * 修改前置条件:
 * - 先确认 king_console/app.py 只从 king_console/static/ 提供部署态静态资源
 * - 先确认 web_ui/index.html 是 8099 的唯一 HTML 源
 * 修改约束:
 * - 禁止再把 ../static 当 publicDir，避免源码与产物互相覆盖
 * - build 产物只允许输出到 ../static，由 Vite 统一生成
 */
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'path';

export default defineConfig({
  plugins: [react()],
  root: __dirname,
  publicDir: resolve(__dirname, 'public'),
  server: {
    proxy: {
      '/api': { target: 'http://localhost:8099', changeOrigin: true },
    },
  },
  define: {
    'process.env.NODE_ENV': JSON.stringify('production'),
  },
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
    },
  },
  build: {
    outDir: resolve(__dirname, '../static'),
    emptyOutDir: true,
    assetsDir: 'js',
    rollupOptions: {
      output: {
        entryFileNames: 'js/console-[name]-[hash:8].js',
        chunkFileNames: 'js/console-[name]-[hash:8].js',
        assetFileNames: 'js/console-[name]-[hash:8][extname]',
        manualChunks: {
          'vendor-react': ['react', 'react-dom'],
        },
      },
    },
  },
});
