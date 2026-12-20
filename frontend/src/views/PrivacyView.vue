<script setup lang="ts">
import { useRouter } from "vue-router"

const router = useRouter()
</script>

<template>
  <div class="privacy-page">
    <div class="card">
      <div class="head">
        <h1>隐私与数据说明</h1>
        <button class="btn" @click="router.back()">返回</button>
      </div>
      <p>PersonalCopilot 是一个个人生活管理助手。我们只收集为提供功能所必需的数据，并按账号隔离存储。</p>

      <h2>我们存储哪些数据</h2>
      <ul>
        <li>账号信息：用户名、密码哈希（PBKDF2，不保存明文）、角色、注册时间。</li>
        <li>你主动录入或通过对话产生的数据：个人任务、长期目标、复盘、规划与重规划记录、偏好记忆、日程、账单、事务卡片、知识库文档与对话摘要。</li>
        <li>偏好与知识库向量用于检索；偏好向量存放在你的专属记录中，按用户与模型隔离。</li>
      </ul>

      <h2>数据如何使用</h2>
      <ul>
        <li>任务规划与复盘时，系统会把必要的文本（需求、偏好、任务标题等）发送到所配置的模型服务生成结果。</li>
        <li>偏好召回与知识库检索会把查询文本发送到所配置的向量服务。</li>
        <li>数据不会用于训练模型，也不会提供给第三方用于营销。</li>
      </ul>

      <h2>你的权利</h2>
      <ul>
        <li><strong>导出：</strong>在「设置」页一键导出全部个人数据（JSON）。</li>
        <li><strong>删除：</strong>在「设置」页输入密码后可注销账号，系统会彻底删除你的全部业务数据，不可恢复。</li>
        <li><strong>更正：</strong>任务、目标、记忆与偏好均可随时编辑或删除。</li>
      </ul>

      <h2>安全措施</h2>
      <ul>
        <li>所有业务接口都需要登录令牌，并按用户 ID 严格隔离查询与写入。</li>
        <li>写操作（创建任务、确认规划、应用重规划等）均需人工确认，并经幂等键防止重复执行。</li>
        <li>管理员仅能查看汇总统计与账号列表，无法读取你的密码或偏好向量明文。</li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.privacy-page { max-width: 760px; margin: 24px auto; padding: 0 16px; }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px 28px; line-height: 1.8; }
.head { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
h1 { font-size: 20px; margin: 0; }
h2 { font-size: 15px; margin: 18px 0 6px; }
p, li { font-size: 13px; color: var(--text-2); }
ul { padding-left: 20px; margin: 4px 0; }
.btn { border: 1px solid var(--border); background: var(--surface); color: var(--text-1); border-radius: var(--radius-sm); padding: 6px 12px; font-size: 13px; cursor: pointer; }
</style>
