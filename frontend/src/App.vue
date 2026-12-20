<script setup lang="ts">
import { computed, onMounted, ref } from "vue"
import { useRoute } from "vue-router"
import AppHeader from "./components/AppHeader.vue"
import { fetchPublicRuntime } from "./services/adminClient"

const route = useRoute()
// 登录/注册页是独立全屏页面，不显示主导航侧栏
const isAuthPage = computed(() => route.name === "login")
const announcement = ref("")

onMounted(async () => {
  const runtime = await fetchPublicRuntime()
  announcement.value = runtime.announcement.trim()
})
</script>

<template>
  <div class="app-shell" :class="{ 'is-auth': isAuthPage }">
    <AppHeader v-if="!isAuthPage" />
    <main class="app-main">
      <div v-if="announcement && !isAuthPage" class="announcement-banner" role="status">
        {{ announcement }}
      </div>
      <router-view />
    </main>
  </div>
</template>

<style scoped>
.app-shell {
  display: flex;
  min-height: 100vh;
}

.app-main {
  flex: 1;
  min-width: 0;
  padding: 28px;
  max-width: 1280px;
  width: 100%;
}

/* 登录页铺满视口，不加主区内边距与宽度限制 */
.app-shell.is-auth .app-main {
  padding: 0;
  max-width: none;
}

.announcement-banner {
  background: var(--warning-weak, #fef9c3);
  border: 1px solid var(--warning, #fcd34d);
  color: #854d0e;
  border-radius: 8px;
  padding: 8px 14px;
  font-size: 13px;
  margin-bottom: 16px;
}

@media (max-width: 860px) {
  .app-main {
    padding: 16px 14px 32px;
  }

  .app-shell.is-auth .app-main {
    padding: 0;
  }
}
</style>
