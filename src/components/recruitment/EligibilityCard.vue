<!-- 资格卡：警考雷达岗位匹配所需的个人条件，可随时编辑；雷达页/个人中心/移动端三处共用 -->
<template>
  <section class="elig-card">
    <header class="elig-head">
      <div class="elig-title">
        <span class="elig-eyebrow">警考雷达 · 个人条件</span>
        <h3>我的资格卡</h3>
      </div>
      <div class="elig-head-actions">
        <span v-if="completed" class="elig-status elig-status--done">已完善 · 可随时修改</span>
        <span v-else class="elig-status elig-status--todo">待完善</span>
        <button type="button" class="elig-toggle" @click="toggle">
          {{ open ? '收起' : (completed ? '修改资料' : '去完善') }}
        </button>
      </div>
    </header>

    <p v-if="missing.length" class="elig-hint">
      还差 {{ missing.length }} 项：{{ missing.map((f) => fieldLabel(f)).join('、') }}。补齐后岗位会自动显示匹配诊断。
    </p>
    <p v-else class="elig-hint elig-hint--done">
      条件已齐全，匹配结果会随资料更新自动重算。修改后点保存即可。
    </p>

    <form v-if="open" class="elig-form" @submit.prevent="save">
      <div class="elig-grid">
        <label class="elig-field">
          <span>最高学历 <i>*</i></span>
          <select v-model="form.degree">
            <option value="">请选择</option>
            <option v-for="d in degrees" :key="d" :value="d">{{ d }}</option>
          </select>
        </label>
        <label class="elig-field">
          <span>所学专业 <i>*</i></span>
          <input v-model="form.major_name" type="text" placeholder="如：法学、计算机科学与技术" />
        </label>
        <label class="elig-field">
          <span>专业类别</span>
          <input v-model="form.major_category" type="text" placeholder="如：法学类、计算机类（选填）" />
        </label>
        <label class="elig-field">
          <span>毕业年份</span>
          <input v-model.number="form.graduation_year" type="number" min="1980" max="2100" placeholder="如：2026" />
        </label>
        <label class="elig-field">
          <span>是否应届 <i>*</i></span>
          <select v-model="form.fresh_grad">
            <option :value="null">请选择</option>
            <option :value="1">是</option>
            <option :value="0">否</option>
          </select>
        </label>
        <label class="elig-field">
          <span>政治面貌 <i>*</i></span>
          <select v-model="form.political_status">
            <option value="">请选择</option>
            <option v-for="p in politicalOptions" :key="p" :value="p">{{ p }}</option>
          </select>
        </label>
        <label class="elig-field">
          <span>性别 <i>*</i></span>
          <select v-model="form.gender">
            <option value="">请选择</option>
            <option value="男">男</option>
            <option value="女">女</option>
          </select>
        </label>
        <label class="elig-field">
          <span>年龄</span>
          <input v-model.number="form.age" type="number" min="16" max="70" placeholder="选填" />
        </label>
        <label class="elig-field">
          <span>基层工作年限</span>
          <input v-model.number="form.grassroots_years" type="number" min="0" max="50" placeholder="0" />
        </label>
        <label class="elig-field">
          <span>退役大学生士兵</span>
          <select v-model="form.veteran">
            <option :value="0">否</option>
            <option :value="1">是</option>
          </select>
        </label>
        <label class="elig-field">
          <span>身体条件符合要求</span>
          <select v-model="form.physical_ok">
            <option :value="null">未确定</option>
            <option :value="1">符合</option>
            <option :value="0">不符合</option>
          </select>
        </label>
        <label class="elig-field">
          <span>意向地区</span>
          <input v-model="preferredRegionsText" type="text" placeholder="如：浙江、江苏（逗号分隔，选填）" />
        </label>
      </div>
      <div class="elig-actions">
        <button type="button" class="elig-btn elig-btn--ghost" @click="open = false">取消</button>
        <button type="submit" class="elig-btn elig-btn--primary" :disabled="saving">
          {{ saving ? '保存中…' : '保存资料' }}
        </button>
      </div>
    </form>
    <p v-if="message" class="elig-message" :class="{ 'elig-message--error': messageError }">{{ message }}</p>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue';
import { apiClient } from '@/services/api/client';

const emit = defineEmits<{ (e: 'saved'): void }>();

const FIELD_LABELS: Record<string, string> = {
  degree: '最高学历',
  major_name: '所学专业',
  fresh_grad: '是否应届',
  political_status: '政治面貌',
  gender: '性别'
};
const degrees = ['大专', '本科', '硕士', '博士'];
const politicalOptions = ['群众', '共青团员', '中共党员', '中共预备党员', '民主党派'];

const open = ref(false);
const saving = ref(false);
const completed = ref(false);
const missing = ref<string[]>([]);
const message = ref('');
const messageError = ref(false);
const preferredRegionsText = ref('');

const form = reactive<any>({
  degree: '',
  major_name: '',
  major_category: '',
  graduation_year: null,
  fresh_grad: null,
  age: null,
  political_status: '',
  gender: '',
  veteran: 0,
  grassroots_years: 0,
  physical_ok: null,
  preferred_regions: []
});

async function request<T>(url: string, config: any = {}) {
  const response = await apiClient.request<T>({ url, baseURL: '', ...config });
  return response.data;
}

function fieldLabel(field: string): string {
  return FIELD_LABELS[field] || field;
}

function applyEligibility(data: any): void {
  if (!data) return;
  for (const key of Object.keys(form)) {
    if (data[key] !== undefined && data[key] !== null) form[key] = data[key];
  }
  form.graduation_year = data.graduation_year ?? null;
  form.fresh_grad = data.fresh_grad ?? null;
  form.age = data.age ?? null;
  form.physical_ok = data.physical_ok ?? null;
  preferredRegionsText.value = (data.preferred_regions || []).join('、');
  completed.value = !!data.completed;
  missing.value = data.missing || [];
}

async function load(): Promise<void> {
  try {
    const data = await request<any>('/api/recruitment/eligibility', { method: 'GET' });
    applyEligibility(data);
  } catch {
    // 未登录或接口不可用时静默降级，不阻塞页面
  }
}

function toggle(): void {
  open.value = !open.value;
  if (!open.value) message.value = '';
}

async function save(): Promise<void> {
  saving.value = true;
  message.value = '';
  messageError.value = false;
  try {
    const payload = {
      ...form,
      graduation_year: form.graduation_year === '' ? null : form.graduation_year,
      fresh_grad: form.fresh_grad === '' ? null : form.fresh_grad,
      age: form.age === '' ? null : form.age,
      physical_ok: form.physical_ok === '' ? null : form.physical_ok,
      preferred_regions: preferredRegionsText.value
        .split(/[、,，\s]+/)
        .map((s) => s.trim())
        .filter(Boolean)
    };
    const data = await request<any>('/api/recruitment/eligibility', {
      method: 'PUT',
      data: payload
    });
    applyEligibility(data);
    open.value = false;
    message.value = '资料已保存，匹配结果已更新';
    emit('saved');
  } catch (e) {
    messageError.value = true;
    message.value = e instanceof Error ? e.message : '保存失败，请重试';
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  void load();
});

defineExpose({ reload: load, openForm: () => (open.value = true) });
</script>

<style scoped>
.elig-card {
  padding: 16px 18px;
  border: 1px solid #e8eaf0;
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 2px 12px rgba(26, 43, 95, 0.04);
}
.elig-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.elig-title h3 {
  margin: 2px 0 0;
  color: #1a2b5f;
  font-size: 16px;
}
.elig-eyebrow {
  color: #c41e3a;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
}
.elig-head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.elig-status {
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
}
.elig-status--done {
  background: #ecfdf5;
  color: #10b981;
}
.elig-status--todo {
  background: #fff7e6;
  color: #d48806;
}
.elig-toggle {
  padding: 6px 14px;
  border: 1px solid #e8eaf0;
  border-radius: 10px;
  background: #fff;
  color: #1a2b5f;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.3s;
}
.elig-toggle:hover {
  border-color: #1a2b5f;
  background: #f0f4ff;
}
.elig-hint {
  margin: 10px 0 0;
  color: #8a8faa;
  font-size: 12px;
  line-height: 1.5;
}
.elig-hint--done {
  color: #10b981;
}
.elig-form {
  margin-top: 14px;
}
.elig-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.elig-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.elig-field > span {
  color: #5a6488;
  font-size: 12px;
}
.elig-field i {
  color: #c41e3a;
  font-style: normal;
}
.elig-field select,
.elig-field input {
  padding: 8px 10px;
  border: 1px solid #e8eaf0;
  border-radius: 10px;
  background: #fafbfc;
  color: #1a2b5f;
  font-size: 13px;
  outline: none;
  transition: all 0.3s;
}
.elig-field select:focus,
.elig-field input:focus {
  border-color: #1a2b5f;
  background: #fff;
}
.elig-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 16px;
}
.elig-btn {
  padding: 8px 18px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.3s;
}
.elig-btn--ghost {
  border: 1px solid #e8eaf0;
  background: #fff;
  color: #5a6488;
}
.elig-btn--primary {
  border: 0;
  background: linear-gradient(135deg, #1a2b5f, #1e3470);
  color: #fff;
}
.elig-btn--primary:hover {
  box-shadow: 0 4px 16px rgba(26, 43, 95, 0.3);
}
.elig-btn--primary:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.elig-message {
  margin: 12px 0 0;
  color: #10b981;
  font-size: 12px;
}
.elig-message--error {
  color: #e8384f;
}
@media (max-width: 760px) {
  .elig-grid {
    grid-template-columns: 1fr 1fr;
  }
}
</style>
