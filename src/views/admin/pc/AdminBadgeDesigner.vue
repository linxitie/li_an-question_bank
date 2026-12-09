<template>
  <div class="badge-page">
    <AdminPageHeader title="徽章设计 / 发布" desc="设计徽章 → 保存快照 → 发布绑定到成就">
      <template #actions>
        <button class="adm-btn adm-btn--primary" type="button" @click="openWorkbench">
          打开设计工作台
        </button>
      </template>
    </AdminPageHeader>

    <section class="badge-card">
      <h3 class="badge-card__title">发布徽章</h3>
      <p class="badge-card__desc">
        选一个成就，填上工作台里保存的快照 id，把生成的徽章图绑定到该成就。
      </p>

      <label class="badge-field">
        <span class="badge-field__label">绑定成就</span>
        <select v-model="selectedAchievementId" class="adm-select" :disabled="loading">
          <option value="" disabled>请选择成就</option>
          <option
            v-for="a in achievementOptions"
            :key="a.achievement_id"
            :value="a.achievement_id"
          >[{{ a.category }}] {{ a.name }}</option>
        </select>
        <em v-if="loading" class="badge-field__hint">成就列表加载中…</em>
        <em v-else-if="achievementOptions.length === 0" class="badge-field__hint">暂无成就数据（后端未启动或无权限）</em>
      </label>

      <label class="badge-field">
        <span class="badge-field__label">快照 id</span>
        <input
          v-model="snapshotIdInput"
          class="adm-input"
          type="text"
          placeholder="snp_xxxxxxxx_xxxxxx"
          spellcheck="false"
          @keyup.enter="doPublish"
        />
        <em class="badge-field__hint">在工作台保存快照后，快照 id 见快照库列表</em>
      </label>

      <div class="badge-actions">
        <button
          class="adm-btn adm-btn--primary"
          type="button"
          :disabled="publishing"
          @click="doPublish"
        >{{ publishing ? '发布中…' : '发布' }}</button>
      </div>

      <div v-if="result" class="badge-result">
        <img
          v-if="result.badge_image_url"
          class="badge-result__img"
          :src="result.badge_image_url"
          alt="徽章预览"
        />
        <div class="badge-result__meta">
          <p>已绑定成就 #{{ result.achievement_id }}（tier {{ result.tier }}）</p>
          <p class="badge-result__id">media_asset_id：{{ result.media_asset_id }}</p>
          <a v-if="result.badge_image_url" class="badge-result__url" :href="result.badge_image_url" target="_blank" rel="noopener">
            {{ result.badge_image_url }}
          </a>
        </div>
      </div>
    </section>

    <section class="badge-flow">
      <h3 class="badge-flow__title">操作流程</h3>
      <ol class="badge-flow__steps">
        <li>在「设计工作台」里设计徽章（新标签页打开 :8080）；</li>
        <li>点「保存快照」，在快照库里拿到快照 id（<code>snp_xxxxxxxx_xxxxxx</code>）；</li>
        <li>回到本页，选择要绑定的成就、填快照 id，点「发布」完成绑定。</li>
      </ol>
      <p class="badge-flow__note">提示：工作台保存快照后，快照 id 见快照库列表。</p>
    </section>
  </div>
</template>

<script setup lang="ts">
/**
 * 徽章设计 / 发布管理页（徽章生成器接入 P1 · follow-up UI 进入通道）。
 *
 * 把裸 API `POST /api/achievements/{id}/badge` 变成可点击界面：
 *   - 顶部「打开设计工作台」跳后端 BADGE_RENDER_URL（默认 8080）；
 *   - 主体一个「发布徽章」卡片：选成就 + 填快照 id → publishBadge → 预览结果。
 *
 * 手写页范式同 `src/views/admin/materials.vue`（AdminPageHeader / ElMessage / errorMessage）。
 */
import { onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { AdminPageHeader } from '@/components/admin';
import { errorMessage } from '@/utils/apiError';
import { fetchAchievementWall, publishBadge, type PublishBadgeResult } from '@/modules/growth/api';

/** 与后端 BADGE_RENDER_URL 对应；打开徽章设计工作台（独立渲染服务）。 */
const WORKBENCH_URL = 'http://127.0.0.1:8080';

interface AchievementOption {
  achievement_id: number;
  name: string;
  category: string;
}

const loading = ref(false);
const achievementOptions = ref<AchievementOption[]>([]);
const selectedAchievementId = ref<number | ''>('');
const snapshotIdInput = ref('');
const publishing = ref(false);
const result = ref<PublishBadgeResult | null>(null);

function openWorkbench(): void {
  window.open(WORKBENCH_URL, '_blank');
}

onMounted(async () => {
  loading.value = true;
  try {
    const wall = await fetchAchievementWall();
    const list: AchievementOption[] = [];
    for (const [category, items] of Object.entries(wall.categories || {})) {
      for (const it of items) {
        list.push({ achievement_id: it.achievement_id, name: it.name, category });
      }
    }
    achievementOptions.value = list;
  } catch (e) {
    ElMessage.error(errorMessage(e, '成就列表加载失败'));
  } finally {
    loading.value = false;
  }
});

async function doPublish(): Promise<void> {
  const achievementId = Number(selectedAchievementId.value);
  if (!achievementId) {
    ElMessage.warning('请先选择要绑定的成就');
    return;
  }
  const snapshotId = snapshotIdInput.value.trim();
  if (!snapshotId) {
    ElMessage.warning('请输入快照 id（在工作台保存快照后获取）');
    return;
  }
  publishing.value = true;
  result.value = null;
  try {
    const res = await publishBadge(achievementId, snapshotId);
    result.value = res;
    ElMessage.success(`已发布：成就 #${res.achievement_id}（tier ${res.tier}）`);
  } catch (e) {
    ElMessage.error(errorMessage(e, '发布失败'));
  } finally {
    publishing.value = false;
  }
}
</script>

<style scoped>
.badge-page {
  max-width: 720px;
  font-family: var(--adm-font);
  color: var(--adm-text);
}

.badge-card {
  background: var(--adm-surface, #fff);
  border: 1px solid var(--adm-line, #eaeef7);
  border-radius: 12px;
  padding: 20px;
  margin-bottom: 20px;
}

.badge-card__title {
  margin: 0 0 4px;
  font-size: 16px;
  font-weight: 700;
  color: var(--adm-text, #1a2030);
}

.badge-card__desc {
  margin: 0 0 16px;
  font-size: 12px;
  color: var(--adm-text-weak);
}

.badge-field {
  display: block;
  margin-bottom: 16px;
}

.badge-field__label {
  display: block;
  margin-bottom: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--adm-text);
}

.badge-field .adm-select,
.badge-field .adm-input {
  width: 100%;
  max-width: 420px;
}

.badge-field__hint {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  font-style: normal;
  color: var(--adm-text-weak);
}

.badge-actions {
  margin-bottom: 8px;
}

.badge-result {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-top: 16px;
  padding: 12px;
  border: 1px solid var(--adm-line, #eaeef7);
  border-radius: 8px;
  background: var(--adm-bg, #f7f9fc);
}

.badge-result__img {
  width: 96px;
  height: 96px;
  object-fit: contain;
  background: #fff;
  border-radius: 8px;
  flex: none;
}

.badge-result__meta p {
  margin: 0 0 4px;
  font-size: 13px;
}

.badge-result__id {
  color: var(--adm-text-weak);
  font-size: 12px;
}

.badge-result__url {
  font-size: 12px;
  word-break: break-all;
  color: var(--adm-link, #4054e0);
}

.badge-flow {
  background: var(--adm-surface, #fff);
  border: 1px solid var(--adm-line, #eaeef7);
  border-radius: 12px;
  padding: 20px;
}

.badge-flow__title {
  margin: 0 0 10px;
  font-size: 16px;
  font-weight: 700;
}

.badge-flow__steps {
  margin: 0 0 8px;
  padding-left: 20px;
  font-size: 13px;
  line-height: 1.9;
}

.badge-flow__steps code {
  font-family: var(--adm-mono, ui-monospace, monospace);
  font-size: 12px;
  background: var(--adm-bg, #f1f3f8);
  padding: 1px 5px;
  border-radius: 4px;
}

.badge-flow__note {
  margin: 0;
  font-size: 12px;
  color: var(--adm-text-weak);
}
</style>
