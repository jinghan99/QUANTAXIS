import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import './styles/global.css'
import App from './App.vue'
import { router } from './router'
import { parseConfiguration } from './navigation'
import { setPortalConfig, setPortalConfigError } from './config'

async function start(): Promise<void> {
  document.documentElement.classList.add('dark')
  try {
    const response = await fetch(`${import.meta.env.BASE_URL}portal-config.json`, { cache: 'no-store', signal: AbortSignal.timeout(5000) })
    if (!response.ok) throw new Error(`环境配置 HTTP ${response.status}`)
    setPortalConfig(parseConfiguration(await response.json()))
  } catch (error) {
    setPortalConfigError(error instanceof Error ? error.message : String(error))
  }

  const app = createApp(App)
  app.use(ElementPlus, { locale: zhCn })
  app.use(router)
  app.mount('#app')
}

void start()
