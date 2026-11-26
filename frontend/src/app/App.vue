<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import SideNav from './components/SideNav.vue'
import AppIcon from '../shared/components/AppIcon.vue'
import { getReadiness } from '../api/system'
import { useAsync } from '../shared/composables/useAsync'
import { portalConfig } from './config'

const route = useRoute()
const mobileNav = ref(false)
const health = useAsync(getReadiness)
let timer: number | null = null

const title = computed(() => String(route.meta.title ?? '驾驶舱'))
const caption = computed(() => String(route.meta.caption ?? 'Cockpit'))
const ready = computed(() => health.data.value?.status === 'ready')
const healthText = computed(() => {
  if (health.loading.value && !health.loaded.value) return '检测中'
  return ready.value ? '后端就绪' : '后端不可用'
})
const environment = computed(() => portalConfig.value.environment)
const label = computed(() => portalConfig.value.label)

function refreshHealth(): void {
  void health.run()
}

onMounted(() => {
  refreshHealth()
  timer = window.setInterval(refreshHealth, 30000)
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div class="shell">
    <aside class="shell-side">
      <SideNav :environment="environment" :label="label" />
    </aside>

    <el-drawer v-model="mobileNav" direction="ltr" size="264px" :with-header="false"
               class="nav-drawer" append-to-body>
      <SideNav :environment="environment" :label="label" @navigate="mobileNav = false" />
    </el-drawer>

    <div class="shell-main">
      <header class="topbar">
        <button type="button" class="hamburger" aria-label="打开导航" @click="mobileNav = true">
          <AppIcon name="menu" :size="20" />
        </button>
        <div class="topbar-title">
          <span class="eyebrow">{{ caption }}</span>
          <h1>{{ title }}</h1>
        </div>
        <div class="topbar-meta">
          <span class="env-badge mono">{{ environment }}</span>
          <button type="button" class="health" :class="{ ok: ready }" @click="refreshHealth">
            <span class="dot" :class="{ live: ready }" />
            <span>{{ healthText }}</span>
          </button>
        </div>
      </header>

      <main class="content">
        <router-view />
      </main>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  height: 100vh;
  height: 100dvh;
  overflow: hidden;
  background: var(--bg-main);
}

.shell-side {
  width: var(--sidebar-width);
  flex-shrink: 0;
  min-height: 0;
}

.shell-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.topbar {
  height: var(--topbar-height);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 20px;
  border-bottom: 1px solid var(--border-color);
  background: rgba(20, 26, 36, 0.86);
  backdrop-filter: blur(8px);
}

.hamburger {
  display: none;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}

.topbar-title {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
  min-width: 0;
}

.topbar-title h1 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.topbar-title .eyebrow {
  font-size: 9px;
  letter-spacing: 1.4px;
}

.topbar-meta {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
}

.env-badge {
  padding: 2px 8px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  font-size: 10px;
  letter-spacing: 1px;
  text-transform: uppercase;
  color: var(--text-secondary);
}

.health {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
  font-size: 11px;
  cursor: pointer;
}

.health.ok {
  color: var(--color-down);
  border-color: rgba(0, 230, 118, 0.35);
}

.content {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 18px 20px 28px;
  background:
    radial-gradient(1200px 400px at 80% -10%, rgba(41, 121, 255, 0.08), transparent 60%),
    var(--bg-main);
}

@media (max-width: 900px) {
  .shell-side {
    display: none;
  }

  .hamburger {
    display: inline-flex;
  }

  .content {
    padding: 12px 12px 24px;
  }

  .topbar {
    padding: 0 12px;
  }

  .topbar-title h1 {
    font-size: 14px;
  }
}

@media (max-width: 520px) {
  .env-badge {
    display: none;
  }

  .health {
    padding: 4px 8px;
  }
}
</style>
