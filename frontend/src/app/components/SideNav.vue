<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import AppIcon from '../../shared/components/AppIcon.vue'
import { primaryNav, researchNav } from '../navigation'

const props = withDefaults(defineProps<{ environment?: string; label?: string }>(), {
  environment: 'dev',
  label: '开发环境',
})
const emit = defineEmits<{ navigate: [] }>()
const route = useRoute()

const activePath = computed(() => route.path)
const allNav = [...primaryNav, ...researchNav]
function isActive(path: string): boolean {
  if (path === '/') return activePath.value === '/'
  const matches = allNav.filter(item =>
    activePath.value === item.path || activePath.value.startsWith(`${item.path}/`))
  const best = matches.sort((left, right) => right.path.length - left.path.length)[0]
  return best?.path === path
}
</script>

<template>
  <div class="side-nav">
    <div class="brand">
      <span class="brand-mark">Q</span>
      <span class="brand-text">
        <strong>QUANTAXIS</strong>
        <small>量化驾驶舱</small>
      </span>
    </div>

    <el-scrollbar class="nav-scroll">
      <p class="nav-caption">主控台</p>
      <router-link
        v-for="item in primaryNav" :key="item.id" :to="item.path" class="nav-item"
        :class="{ 'is-active': isActive(item.path) }" @click="emit('navigate')"
      >
        <AppIcon :name="item.icon" />
        <span class="nav-title">{{ item.title }}</span>
        <span class="nav-caption-en">{{ item.caption }}</span>
      </router-link>

      <p class="nav-caption">研究工作台</p>
      <router-link
        v-for="item in researchNav" :key="item.id" :to="item.path" class="nav-item"
        :class="{ 'is-active': isActive(item.path) }" @click="emit('navigate')"
      >
        <AppIcon :name="item.icon" />
        <span class="nav-title">{{ item.title }}</span>
        <span class="nav-caption-en">{{ item.caption }}</span>
      </router-link>
    </el-scrollbar>

    <div class="nav-footer">
      <div class="env-row">
        <span class="dot live" />
        <span class="mono">{{ props.environment.toUpperCase() }}</span>
        <span class="env-label">{{ props.label }}</span>
      </div>
      <small>本机研究环境 · 不执行交易</small>
    </div>
  </div>
</template>

<style scoped>
.side-nav {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: var(--bg-main);
  border-right: 1px solid var(--border-color);
  padding: 20px 12px 16px;
  min-width: 0;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 2px 8px 22px;
}

.brand-mark {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: var(--radius-md);
  background: linear-gradient(135deg, var(--color-primary), #00e5ff);
  color: #07101f;
  font-weight: 800;
  font-size: 19px;
  font-family: var(--font-mono);
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
  min-width: 0;
}

.brand-text strong {
  font-size: 13px;
  letter-spacing: 1.5px;
  color: var(--text-primary);
}

.brand-text small {
  font-size: 11px;
  color: var(--text-muted);
  letter-spacing: 2px;
}

.nav-scroll {
  flex: 1;
  min-height: 0;
}

.nav-caption {
  margin: 14px 10px 8px;
  font-size: 10px;
  letter-spacing: 1.8px;
  color: var(--text-muted);
  text-transform: uppercase;
}

.nav-item {
  display: grid;
  grid-template-columns: 20px 1fr auto;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  margin-bottom: 2px;
  border-radius: var(--radius-sm);
  color: var(--text-secondary);
  border-left: 2px solid transparent;
  transition: background var(--transition), color var(--transition);
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.04);
  color: var(--text-primary);
  text-decoration: none;
}

.nav-item.is-active {
  background: var(--color-primary-soft);
  color: var(--text-primary);
  border-left-color: var(--color-primary);
}

.nav-title {
  font-size: 13px;
}

.nav-caption-en {
  font-size: 9px;
  letter-spacing: 1px;
  color: var(--text-muted);
  text-transform: uppercase;
}

.nav-footer {
  border-top: 1px solid var(--border-color);
  padding: 14px 8px 0;
}

.env-row {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
  color: var(--text-secondary);
}

.env-label {
  color: var(--text-muted);
  font-size: 10px;
}

.nav-footer small {
  display: block;
  margin-top: 6px;
  font-size: 10px;
  color: var(--text-muted);
  line-height: 1.6;
}

@media (max-width: 860px) {
  .side-nav {
    border-right: 0;
  }
}
</style>
