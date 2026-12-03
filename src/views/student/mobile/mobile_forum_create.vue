<template>
  <div class="mobile-create-page">
    <PostComposerV2
      :visible="true"
      :classes="myClasses"
      :submitting="submitting"
      @update:visible="onClose"
      @submit="submitPost"
    />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import PostComposerV2 from '@/components/forum/PostComposerV2.vue';
import type { PostDraft } from '@/components/forum/PostComposer.vue';
import { useCommunityStore } from '@/modules/community/store';
import { loadMyClasses } from '@/modules/community/classScope';

const router = useRouter();
const store = useCommunityStore();
const myClasses = ref<string[]>([]);
const submitting = ref(false);

onMounted(async () => {
  const scope = await loadMyClasses();
  myClasses.value = scope.classes;
});

function onClose(): void {
  if (window.history.length > 1) router.back();
  else router.push('/mobile/forum');
}

async function submitPost(payload: PostDraft): Promise<void> {
  submitting.value = true;
  try {
    const created = await store.createPost({
      title: '',
      content: payload.content,
      shareType: 'EXPERIENCE',
      titleColor: 'default',
      attachments: payload.attachments.length ? payload.attachments : undefined,
      contentFormat: payload.contentFormat || 'TEXT',
      visibility: payload.visibility,
      visibleClasses: payload.visibility === 'CLASSES' ? payload.visibleClasses : undefined,
      aiTitleEnabled: false,
      titleFromAi: false
    });
    if (!created) {
      ElMessage.error(store.error || '发布失败，请稍后重试');
      return;
    }
    ElMessage.success('发布成功');
    router.push('/mobile/forum');
  } catch (e: any) {
    ElMessage.error(e?.message || store.error || '发布失败');
  } finally {
    submitting.value = false;
  }
}
</script>

<style scoped>
.mobile-create-page { min-height: 100vh; background: #f5f7fa; }
</style>
