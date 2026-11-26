import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

const BACKEND = 'http://127.0.0.1:18089'

export default defineConfig(({ mode }) => {
  const profileName = ['windows-dev', 'ubuntu-dev'].includes(mode) ? mode : process.platform === 'win32' ? 'windows-dev' : 'ubuntu-dev'
  const profile = JSON.parse(readFileSync(new URL(`../deploy/navigation/environments/${profileName}.json`, import.meta.url), 'utf8'))
  const publicConfig = {
    environment: profile.environment,
    label: profile.label,
    strategies: {
      funnel: { enabled: Boolean(profile.funnel_upstream), reason: '未配置本环境漏斗服务' },
      vpa: { enabled: Boolean(profile.vpa_upstream), reason: '未配置本环境 VPA 服务' },
      chanvpa: { enabled: Boolean(profile.chanvpa_upstream), reason: '未配置本环境 ChanVPA 服务' },
    },
  }
  return {
    root: fileURLToPath(new URL(mode === 'test' ? '../' : './', import.meta.url)),
    plugins: [vue(), {
      name: 'portal-runtime-configuration',
      configureServer(server) {
        server.middlewares.use('/portal-config.json', (_request, response) => {
          response.setHeader('Content-Type', 'application/json; charset=utf-8')
          response.setHeader('Cache-Control', 'no-store')
          response.end(JSON.stringify(publicConfig))
        })
      },
    }],
    server: {
      host: '0.0.0.0',
      port: 19091,
      strictPort: true,
      // WSL/DrvFs mounts do not always deliver inotify events; polling keeps
      // HMR reliable for browser functional tests on /mnt/e.
      watch: { usePolling: true, interval: 300 },
      proxy: {
        // One backend hosts every strategy adapter; no separate strategy ports.
        '^/strategies/funnel(?:/|$)': { target: BACKEND },
        '/vpa/api/': { target: BACKEND },
        '/chanvpa/api/': { target: BACKEND },
        '/desk/': { target: BACKEND },
        '/signals/': { target: BACKEND },
        '/data/collection': { target: BACKEND },
        '/data/calendar': { target: BACKEND },
        '/scheduler/': { target: BACKEND },
        '/readiness': { target: BACKEND },
        '/chan/': { target: BACKEND },
        '/qifi': { target: BACKEND },
        '/qifis': { target: BACKEND },
        '/qifirealtime': { target: BACKEND },
      },
    },
    test: {
      environment: 'happy-dom',
      include: ['tests/frontend/**/*.test.ts'],
      alias: {
        vitest: fileURLToPath(import.meta.resolve('vitest')),
        '@vue/test-utils': fileURLToPath(import.meta.resolve('@vue/test-utils')),
        'lightweight-charts': fileURLToPath(new URL('./node_modules/lightweight-charts', import.meta.url)),
        'vue-router': fileURLToPath(new URL('./node_modules/vue-router/dist/vue-router.mjs', import.meta.url)),
      },
    },
    resolve: {
      alias: [
        {
          find: /^element-plus$/,
          replacement: fileURLToPath(new URL('./node_modules/element-plus/es/index.mjs', import.meta.url)),
        },
      ],
    },
  }
})
