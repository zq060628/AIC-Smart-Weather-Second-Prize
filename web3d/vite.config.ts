import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { viteStaticCopy } from 'vite-plugin-static-copy'

export default defineConfig(({mode}) => ({
  plugins: [
    react(),
    viteStaticCopy({ targets: [
      { src: 'node_modules/cesium/Build/Cesium/Workers', dest: 'cesiumStatic' },
      { src: 'node_modules/cesium/Build/Cesium/ThirdParty', dest: 'cesiumStatic' },
      { src: 'node_modules/cesium/Build/Cesium/Assets', dest: 'cesiumStatic' },
      { src: 'node_modules/cesium/Build/Cesium/Widgets', dest: 'cesiumStatic' }
    ]})
  ],
  server: { port: 5173, proxy: { '/api': loadEnv(mode, '.', 'AEROWEATHER_').AEROWEATHER_API_TARGET || 'http://127.0.0.1:8000' } }
}))
