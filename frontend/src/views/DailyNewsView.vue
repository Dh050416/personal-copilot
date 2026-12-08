<script setup lang="ts">
import { onMounted, ref } from "vue"
import { fetchDailyNews, type DailyNews } from "../services/dailyNews"

const news = ref<DailyNews | null>(null)
const loading = ref(false)
const error = ref("")

async function load(): Promise<void> {
  loading.value = true
  error.value = ""
  try {
    news.value = await fetchDailyNews()
  } catch (e) {
    error.value = e instanceof Error ? e.message : "新闻加载失败"
  } finally {
    loading.value = false
  }
}

function reload(): void {
  void load()
}

onMounted(() => {
  void load()
})
</script>

<template>
  <main class="daily-news">
    <header class="page-head">
      <div>
        <h1>每日要点</h1>
        <p v-if="news" class="sub">每天 09:00 准时更新 · {{ news.date }}</p>
        <p v-else class="sub">每天 09:00 准时更新</p>
      </div>
      <button class="refresh-btn" :disabled="loading" @click="reload">
        {{ loading ? "加载中…" : "刷新" }}
      </button>
    </header>

    <p v-if="news?.source" class="source-line">{{ news.source }}</p>

    <div v-if="loading && !news" class="state">正在加载今日要点…</div>

    <div v-else-if="error" class="state error">
      <p>{{ error }}</p>
      <button class="refresh-btn" @click="reload">重试</button>
    </div>

    <template v-else-if="news">
      <section v-for="(section, i) in news.sections" :key="i" class="news-section">
        <h2 class="section-title">{{ section.title }}</h2>
        <ul class="news-list">
          <li v-for="(item, j) in section.items" :key="j" class="news-item">
            <span class="idx">{{ j + 1 }}</span>
            <a v-if="item.link" class="news-link" :href="item.link" target="_blank" rel="noopener noreferrer">
              {{ item.title }}
            </a>
            <span v-else class="news-text">{{ item.title }}</span>
          </li>
        </ul>
      </section>

      <p v-if="!news.sections.length" class="state">今日暂无内容。</p>
    </template>
  </main>
</template>

<style scoped>
.daily-news {
  max-width: 860px;
  margin: 0 auto;
  padding: 32px 24px 64px;
}

.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 8px;
}

h1 {
  font-size: 22px;
  font-weight: 600;
  margin: 0;
  color: var(--text-1);
}

.sub {
  font-size: 13px;
  color: var(--text-3);
  margin: 4px 0 0;
}

.source-line {
  font-size: 12px;
  color: var(--text-3);
  margin: 0 0 24px;
}

.refresh-btn {
  padding: 7px 16px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-hover);
  color: var(--text-1);
  font-size: 13px;
  cursor: pointer;
  transition: background 0.12s;
}

.refresh-btn:hover:not(:disabled) {
  background: var(--accent);
  color: #fff;
}

.refresh-btn:disabled {
  opacity: 0.5;
  cursor: default;
}

.state {
  padding: 48px 0;
  text-align: center;
  color: var(--text-3);
  font-size: 14px;
}

.state.error {
  color: var(--danger);
}

.news-section {
  margin-bottom: 32px;
}

.section-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--text-1);
  margin: 0 0 12px;
  padding-left: 12px;
  border-left: 3px solid var(--accent);
}

.news-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.news-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px solid var(--border);
}

.news-item:last-child {
  border-bottom: none;
}

.idx {
  flex-shrink: 0;
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: var(--surface-hover);
  color: var(--text-2);
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 1px;
}

.news-link {
  color: var(--text-1);
  text-decoration: none;
  font-size: 14px;
  line-height: 1.5;
  flex: 1;
}

.news-link:hover {
  color: var(--accent);
  text-decoration: underline;
}

.news-text {
  color: var(--text-1);
  font-size: 14px;
  line-height: 1.5;
  flex: 1;
}
</style>
