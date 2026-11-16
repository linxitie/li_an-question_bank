<template>
  <button v-if="todayCount > 0" class="pending-review-banner" type="button" @click="$emit('review')">
    <span class="banner-dot" />
    <strong>今日新增待审核：{{ todayCount }} 条</strong>
    <span class="banner-total">当前共 {{ totalCount }} 条</span>
    <span class="banner-action">立即审核 →</span>
  </button>
</template>

<script setup lang="ts">
defineProps<{
  todayCount: number;
  totalCount: number;
}>();

defineEmits<{
  (e: 'review'): void;
}>();
</script>

<style scoped>
.pending-review-banner {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 16px;
  margin: 0 0 16px;
  border: 1px solid #f3c7cf;
  border-radius: 10px;
  background: #fff5f6;
  color: #9f1239;
  cursor: pointer;
  text-align: left;
  font: inherit;
}

.pending-review-banner:hover {
  background: #ffecef;
  border-color: #e9a8b5;
}

.banner-dot {
  width: 8px;
  height: 8px;
  flex: 0 0 8px;
  border-radius: 50%;
  background: #c41e3a;
}

.banner-total {
  color: #b06a76;
  font-size: 12px;
}

.banner-action {
  margin-left: auto;
  font-size: 12px;
  font-weight: 700;
}
</style>
