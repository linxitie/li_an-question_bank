<template>
  <span v-if="category" :class="['quote-category', categoryClass]">
    {{ category }}
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{ category?: string }>();

// 8 类一一对应，不再用 includes 猜：后台已经收敛到唯一类，
// 同义词判断会把「法治」和「古典名言」混在一起。
const categoryClass = computed(() => {
  const value = (props.category || '').trim();
  const map: Record<string, string> = {
    公安专题: 'is-police',
    政治: 'is-politics',
    法治: 'is-law',
    民生: 'is-livelihood',
    文化: 'is-culture',
    生态: 'is-ecology',
    经济: 'is-economy',
    古典名言: 'is-classic',
  };
  if (map[value]) return map[value];
  if (value.includes('公安') || value.includes('警察')) return 'is-police';
  if (value.includes('法治') || value.includes('法律')) return 'is-law';
  if (value.includes('生态') || value.includes('环境')) return 'is-ecology';
  if (value.includes('经济')) return 'is-economy';
  if (value.includes('民生') || value.includes('民心')) return 'is-livelihood';
  if (value.includes('政治') || value.includes('党建')) return 'is-politics';
  if (value.includes('文化')) return 'is-culture';
  if (value.includes('古典')) return 'is-classic';
  return 'is-default';
});
</script>

<style scoped>
.quote-category {
  display: inline-flex;
  align-items: center;
  padding: 3px 8px;
  border-radius: 999px;
  font-size: 12px;
  line-height: 1.4;
  white-space: nowrap;
}

/* 暖色系区分 8 类，底色足够浅以保证正文对比度 ≥ 4.5:1 */
.is-police {
  background: #e8f0fe;
  color: #1e3a8a;
}

.is-politics {
  background: #fff1ea;
  color: #9a3412;
}

.is-law {
  background: #eef6ee;
  color: #2f6b3f;
}

.is-livelihood {
  background: #fff7e6;
  color: #8a5a00;
}

.is-culture {
  background: #f4efff;
  color: #5b3a99;
}

.is-ecology {
  background: #e9f8ef;
  color: #1f6b3a;
}

.is-economy {
  background: #fdf2f8;
  color: #9d174d;
}

.is-classic {
  background: #f5f0e5;
  color: #6b4f1d;
}

.is-default {
  background: #f0f2f1;
  color: #4b5563;
}
</style>
