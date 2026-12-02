<template>
  <div class="tf-page">
    <div class="tf-nav-sticky"><TeacherNavHeader active-nav="forum" /></div>
      <div class="tf-topbar">
      <header class="tf-head">
        <div class="tf-head-row">
          <h1>论坛管理</h1>
          <section class="tf-filters">
          <input v-model="keyword" placeholder="搜索标题/内容" @keyup.enter="loadPosts" />
          <input v-model="dateFrom" type="date" class="tf-date" title="开始日期" />
          <span class="tf-tilde">~</span>
          <input v-model="dateTo" type="date" class="tf-date" title="结束日期" />
          <select v-model="className">
          <option value="">全部班级</option>
          <option v-for="name in classOptions" :key="name" :value="name">{{ name }}</option>
          </select>
          <button class="tf-btn" @click="loadPosts">查询</button>
          <button class="tf-btn ghost" @click="resetFilters">重置</button>
          </section>
          <div class="tf-head-actions">
            <button class="tf-star-btn" title="我的收藏/喜欢" @click="openFav('favorites')">⭐</button>
            <button class="tf-post-btn" @click="openPostForm">发布新帖</button>
          </div>
        </div>
        <p class="tf-sub">全校帖子可见；只能隐藏本班学生的内容，需填写原因并提交管理员复核。</p>
      </header>

      </div>
    <main class="tf-main">
      <div class="tf-left">

      <p v-if="!canModerate" class="tf-warn">
        当前账号未绑定班级，暂不能隐藏本班学生内容。请先在「班级管理」中创建/绑定班级，并让学生填写班级。
      </p>
      <p v-if="loading" class="tf-empty">加载中…</p>
      <p v-else-if="!posts.length" class="tf-empty">暂无帖子</p>
      <div v-else class="tf-list">
        <article
          v-for="post in posts"
          :key="post.id"
          class="tf-card tf-card-clickable"
          @click="openPost(post)">
          <div class="tf-card-head">
            <UserBadge
              size="sm"
              :src="post.authorAvatar"
              :name="post.author"
              :user-id="post.id"
              :user-type="post.authorType || 'student'" />
            <span class="tf-status" :class="`st-${post.status}`">{{ statusLabel(post.status) }}</span>
            <span v-if="post.isTop" class="tf-pin-badge" :title="pinTitle(post.pinUntil)">置顶 {{ pinCountdown(post.pinUntil) }}</span>
            <span class="tf-title" :style="{ color: titleColorValue(post.titleColor) }"><span v-if="post.aiTitle" class="ai-title-tag">AI生成</span>{{ post.title }}</span>
            <span class="tf-meta">{{ post.authorClass || '未分班' }}</span>
          </div>
          <p class="tf-content"><ForumContent :content="post.content" :format="post.contentFormat" /></p>
          <AttachmentList
            v-if="post.attachments && post.attachments.length"
            :attachments="post.attachments"
            mode="post" />
          <div class="tf-actions">
            <button class="tf-ico" :class="{ on: post.liked }" @click.stop="toggleLike(post)" title="喜欢">
              {{ post.liked ? '❤' : '♡' }} {{ post.likeCount || 0 }}
            </button>
            <button class="tf-ico" :class="{ on: post.favorited }" @click.stop="toggleFavorite(post)" title="收藏">
              {{ post.favorited ? '★' : '☆' }} {{ post.favoriteCount || 0 }}
            </button>
            <button class="tf-link" @click.stop="openPost(post)">查看评论</button>
            <button v-if="post.canPin && post.status === 'NORMAL'" class="tf-link" @click.stop="openPin(post)">
              {{ post.isTop ? '取消置顶' : '置顶' }}
            </button>
            <button v-if="post.canDelete" class="tf-danger" @click.stop="askHidePost(post)">隐藏帖子</button>
          </div>
        </article>
      </div>

      <div v-if="detail" class="tf-modal tf-modal-l2" @click.self="detail = null">
        <div class="tf-modal-card tf-detail-card">
          <button class="tf-close" @click="detail = null">×</button>
          <div class="tf-modal-scroll">
          <h2 :style="{ color: titleColorValue(detail.titleColor) }"><span v-if="detail.aiTitle" class="ai-title-tag">AI生成</span>{{ detail.title }}</h2>
          <p v-if="detail.isTop" class="tf-pin-badge tf-pin-in-detail" :title="pinTitle(detail.pinUntil)">
            置顶 {{ pinCountdown(detail.pinUntil) }}
          </p>
          <div class="tf-detail-author">
            <UserBadge
              size="sm"
              :src="detail.authorAvatar || detail.user?.avatar"
              :name="detail.author"
              :user-id="detail.user?.id"
              :user-type="detail.user?.userType || 'student'" />
            <span class="tf-meta">{{ detail.author }} · {{ detail.authorClass || '未分班' }}</span>
            <span class="tf-meta">{{ formatDateTime(detail.createTime) }}</span>
          </div>
          <p class="tf-content"><ForumContent :content="detail.content" :format="detail.contentFormat" /></p>
          <AttachmentList
            v-if="detail.attachments && detail.attachments.length"
            :attachments="detail.attachments"
            mode="post" />
          <div class="tf-stats tf-detail-actions">
            <button class="tf-detail-act" :class="{ on: detail.liked }" @click.stop="detailPostLike">❤ {{ detail.likeCount || 0 }}</button>
            <button class="tf-detail-act" :class="{ on: detail.favorited }" @click.stop="detailPostFavorite">★ {{ detail.favoriteCount || 0 }}</button>
            <span>💬 {{ detail.commentCount || 0 }}</span>
            <span>👁 {{ detail.viewCount || 0 }}</span>
            <button
              v-if="detail.canPin && detail.status === 'NORMAL'"
              class="tf-detail-act"
              @click.stop="openPin(detail)">
              {{ detail.isTop ? '取消置顶' : '置顶' }}
            </button>
          </div>
          <div class="tf-comment-sort">
            <button
              v-for="s in [{ key: 'time', label: '时间' }, { key: 'likes', label: '点赞' }, { key: 'replies', label: '回复' }]"
              :key="s.key"
              :class="{ on: commentSort === s.key }"
              @click="setCommentSort(s.key as any)">{{ s.label }}</button>
            <button class="tf-sort-order" @click="toggleCommentOrder">{{ commentOrder === 'desc' ? '倒序' : '正序' }}</button>
          </div>
          <h3>评论（{{ comments.length }}）</h3>
          <p v-if="!comments.length" class="tf-empty">暂无评论</p>
          <div v-for="c in comments" :key="c.id" class="tf-comment">
            <div class="tf-comment-head">
              <UserBadge
                size="sm"
                :src="c.user?.avatar"
                :name="c.user?.nickname"
                :user-id="c.user?.id"
                :user-type="c.user?.userType || 'student'" />
              <span class="tf-meta">{{ c.user?.className || '未分班' }}</span>
              <span class="tf-comment-date">{{ formatDateTime(c.createTime) }}</span>
              <button
                v-if="c.canDelete && c.status === 1"
                class="tf-danger small tf-comment-hide"
                @click.stop="askHideComment(c)"
              >
                隐藏评论
              </button>
            </div>
            <div class="tf-comment-body">
              <p><ForumContent :content="c.content" :format="c.contentFormat" /></p>
              <!-- 2026-11-14：评论附件已在正文内联展示，不再汇总（与学生端一致） -->
              <div class="tf-comment-actions">
                <button class="tf-act" :class="{ on: c.liked }" @click.stop="commentLike(c)">❤ {{ c.likeCount || 0 }}</button>
                <button class="tf-act" :class="{ on: c.favorited }" @click.stop="commentFavorite(c)">★ {{ c.favoriteCount || 0 }}</button>
                <button class="tf-act" @click.stop="commentReport(c)">举报</button>
                <button class="tf-act" @click.stop="startReplyComment(c)">回复</button>
                <button v-if="canDeleteOwnComment(c)" class="tf-act tf-act-danger" @click.stop="deleteOwnComment(c)">删除</button>
                <span class="tf-act-r">回复 {{ c.replyCount || 0 }}</span>
              </div>
            </div>
          </div>

          </div>

          <!-- 教师评论输入（与学生端一致：文字 + 发送） -->
          <div class="tf-comment-input">
            <div v-if="replyTarget" class="tf-reply-hint">
              回复 @{{ replyTarget.user?.nickname || replyTarget.author || '匿名' }}
              <button class="tf-reply-cancel" @click="replyTarget = null">取消</button>
            </div>
            <button class="tf-icon-btn" title="表情" @click="showCommentEmoji = !showCommentEmoji">😊</button>
            <FileUploader v-model="commentAttachments" :max-docs="0" class="tf-comment-uploader" />
            <div class="tf-comment-box">
              <InlineCommentEditor
                ref="commentEditorRef"
                v-model="commentDraft"
                placeholder="写下你的评论… Ctrl+Enter 发送"
                :maxlength="2000"
                @submit="submitComment" />
              <button class="tf-fs-btn" title="全屏输入" @click="fullscreenInput = true">⛶</button>
            </div>
            <div v-if="showCommentEmoji" class="tf-emoji-pop">
              <EmojiStickerPicker @select="onEmojiSelect" @close="showCommentEmoji = false" />
            </div>
            <button
              class="tf-btn"
              :disabled="commentSubmitting || !commentDraft.trim()"
              @click="submitComment">
              {{ commentSubmitting ? '发送中…' : '发送' }}
            </button>
          </div>
        </div>
      </div>

      <ModerationReasonDialog
        :visible="reasonDialog.visible"
        :title="reasonDialog.title"
        hint="原因会提交给管理员复核。"
        :submitting="reasonDialog.submitting"
        @close="reasonDialog.visible = false"
        @confirm="submitReason"
      />
      </div>

      <aside class="tf-side">
        <section class="tf-mini-card">
          <h3>今日热门（{{ hotIsWeek ? '近 7 天' : '当天' }}）</h3>
          <p v-if="!hotPosts.length" class="tf-mini-empty">暂无数据</p>
          <template v-else>
            <ul>
              <li v-for="(h, i) in hotPosts.slice(0, 5)" :key="h.id" class="right-item" @click="openPost(h)">
                <span class="right-rank" :class="'rank-' + (i + 1)">{{ i + 1 }}</span>
                <span class="right-title" :style="{ color: titleColorValue(h.titleColor) }">{{ h.title }}</span>
                <span class="right-excerpt">{{ excerptOf(h) }}</span>
                <span class="right-num">{{ h.commentCount || 0 }} 回复</span>
              </li>
            </ul>
            <p class="tf-mini-more" @click="openHotAll">查看更多 →</p>
          </template>
        </section>

        <section class="tf-mini-card">
          <h3>我的帖子</h3>
          <p v-if="!myPosts.length" class="tf-mini-empty">还没有发过帖，去发布第一篇吧</p>
          <template v-else>
            <ul>
              <li v-for="m in myPosts.slice(0, 5)" :key="m.id" class="right-item" @click="openPost(m)">
                <span class="right-title">{{ m.title }}</span>
                <span class="right-excerpt">{{ excerptOf(m) }}</span>
                <span class="right-num">❤ {{ m.likeCount || 0 }} · 💬 {{ m.commentCount || 0 }}</span>
              </li>
            </ul>
            <p class="tf-mini-more" @click="openMyAll">查看更多 →</p>
          </template>
        </section>
      </aside>
    </main>
    <!-- D'：热门帖子前 100 / 我的帖子全部 -->
    <div v-if="showHotAll" class="tf-modal tf-modal-l1" @click.self="showHotAll = false">
      <div class="tf-modal-card tf-fav-card">
        <h3>今日热门 · 前 100 条</h3>
        <div class="tf-hot-range">
          <input v-model="hotFrom" type="date" />
          <span>~</span>
          <input v-model="hotTo" type="date" />
          <button class="tf-btn" @click="openHotAll">查询</button>
        </div>
        <p v-if="hotAllLoading" class="tf-empty">加载中…</p>
        <p v-else-if="!hotAll.length" class="tf-empty">暂无热门</p>
        <div v-else class="tf-fav-list">
          <div v-for="h in hotAll" :key="h.id" class="tf-fav-item" @click="openPost(h)">
            <span class="tf-fav-author">
              <img v-if="h.authorAvatar || (h.user && h.user.avatar)" :src="h.authorAvatar || (h.user && h.user.avatar)" class="tf-fav-avatar" alt="头像" />
              <span v-else class="tf-fav-avatar tf-fav-avatar-text">{{ ((h.author || (h.user && h.user.nickname) || '匿')).charAt(0) }}</span>
              <span class="tf-fav-name">{{ h.author || (h.user && h.user.nickname) || '匿名' }}</span>
              <span class="tf-fav-date">{{ formatDateTime(h.createTime) }}</span>
            </span>
            <span class="tf-fav-title">{{ h.title }}</span>
            <span class="tf-fav-excerpt">{{ excerptOf(h) }}</span>
            <span class="tf-fav-num">❤ {{ h.likeCount || 0 }} · ★ {{ h.favoriteCount || 0 }} · 💬 {{ h.commentCount || 0 }} · 👁 {{ h.viewCount || 0 }}</span>
          </div>
        </div>
        <div class="tf-modal-actions"><button class="tf-btn ghost" @click="showHotAll = false">关闭</button></div>
      </div>
    </div>
    <div v-if="showMyAll" class="tf-modal tf-modal-l1" @click.self="showMyAll = false">
      <div class="tf-modal-card tf-fav-card">
        <h3>我的帖子（全部）</h3>
        <div class="tf-hot-range">
          <input v-model="myKeyword" placeholder="搜索我的帖子…" @keyup.enter="openMyAll" />
          <button class="tf-btn" @click="openMyAll">搜索</button>
        </div>
        <p v-if="myAllLoading" class="tf-empty">加载中…</p>
        <p v-else-if="!myAll.length" class="tf-empty">还没有发过帖</p>
        <div v-else class="tf-fav-list">
          <div v-for="m in myAll" :key="m.id" class="tf-fav-item" @click="openPost(m)">
            <span class="tf-fav-author">
              <img v-if="m.authorAvatar || (m.user && m.user.avatar)" :src="m.authorAvatar || (m.user && m.user.avatar)" class="tf-fav-avatar" alt="头像" />
              <span v-else class="tf-fav-avatar tf-fav-avatar-text">{{ ((m.author || (m.user && m.user.nickname) || '匿')).charAt(0) }}</span>
              <span class="tf-fav-name">{{ m.author || (m.user && m.user.nickname) || '匿名' }}</span>
              <span class="tf-fav-date">{{ formatDateTime(m.createTime) }}</span>
            </span>
            <span class="tf-fav-title">{{ m.title }}</span>
            <span class="tf-fav-excerpt">{{ excerptOf(m) }}</span>
            <span class="tf-fav-num">❤ {{ m.likeCount || 0 }} · ★ {{ m.favoriteCount || 0 }} · 💬 {{ m.commentCount || 0 }} · 👁 {{ m.viewCount || 0 }}</span>
          </div>
        </div>
        <div class="tf-modal-actions"><button class="tf-btn ghost" @click="showMyAll = false">关闭</button></div>
      </div>
    </div>

    <!-- T4：我的收藏 / 我的喜欢 -->
    <div v-if="favVisible" class="tf-modal tf-modal-l1" @click.self="favVisible = false">
      <div class="tf-modal-card tf-fav-card">
        <h3>{{ favTab === 'favorites' ? '我的收藏' : '我的喜欢' }}</h3>
        <div class="tf-fav-tabs">
          <button :class="['tf-fav-tab', { on: favTab === 'favorites' }]" @click="favTab = 'favorites'; loadFavTab()">我的收藏</button>
          <button :class="['tf-fav-tab', { on: favTab === 'likes' }]" @click="favTab = 'likes'; loadFavTab()">我的喜欢</button>
        </div>
        <p v-if="favLoading" class="tf-empty">加载中…</p>
        <p v-else-if="!favList.length" class="tf-empty">
          {{ favTab === 'favorites' ? '还没有收藏的帖子' : '还没有喜欢的帖子' }}
        </p>
        <div v-else class="tf-fav-list">
          <div v-for="p in favList" :key="p.id" class="tf-fav-item" @click="openPost(p)">
            <span class="tf-fav-author">
              <img v-if="p.authorAvatar || (p.user && p.user.avatar)" :src="p.authorAvatar || (p.user && p.user.avatar)" class="tf-fav-avatar" alt="头像" />
              <span v-else class="tf-fav-avatar tf-fav-avatar-text">{{ ((p.author || (p.user && p.user.nickname) || '匿')).charAt(0) }}</span>
              <span class="tf-fav-name">{{ p.author || (p.user && p.user.nickname) || '匿名' }}</span>
              <span class="tf-fav-date">{{ formatDateTime(p.createTime) }}</span>
            </span>
            <span class="tf-fav-title" :style="{ color: titleColorValue(p.titleColor) }">{{ p.title }}</span>
            <span class="tf-fav-excerpt">{{ excerptOf(p) }}</span>
            <span class="tf-fav-num">❤ {{ p.likeCount || 0 }} · ★ {{ p.favoriteCount || 0 }} · 💬 {{ p.commentCount || 0 }} · 👁 {{ p.viewCount || 0 }}</span>
          </div>
        </div>
        <div class="tf-modal-actions">
          <button class="tf-btn ghost" @click="favVisible = false">关闭</button>
        </div>
      </div>
    </div>

    <!-- 置顶时长（2026-11-15）：教师端与管理端同一套 1/3/7/30/永久 -->
    <div v-if="pinDialog.open" class="tf-modal tf-modal-l1" @click.self="closePin">
      <div class="tf-modal-card tf-pin-card">
        <button class="tf-close" @click="closePin">×</button>
        <h2>置顶帖子</h2>
        <p class="tf-pin-tip">置顶后帖子出现在列表最上方；到期自动取消置顶，也可随时手动取消。</p>
        <div class="tf-pin-days">
          <button
            v-for="opt in PIN_DAY_OPTIONS"
            :key="opt.value"
            :class="{ on: pinDialog.days === opt.value }"
            @click="pinDialog.days = opt.value">{{ opt.label }}</button>
        </div>
        <div class="tf-pin-ft">
          <button class="tf-btn" @click="closePin">取消</button>
          <button class="tf-btn tf-btn-primary" :disabled="pinDialog.submitting" @click="submitPin">
            {{ pinDialog.submitting ? '处理中…' : '确认置顶' }}
          </button>
        </div>
      </div>
    </div>

    <!-- P3-07 + 统一发帖弹窗：与管理员端/学生端共用 PostComposer（含草稿、可见范围、置顶） -->
    <PostComposer
      v-model:visible="postForm.visible"
      title="发布新帖"
      :initial="postDraftInitial"
      :can-pin="true"
      :classes="classOptions"
      :submitting="postForm.submitting"
      :saving-draft="postForm.savingDraft"
      @submit="submitPost"
      @save-draft="savePostDraft"
    />

    <div v-if="fullscreenInput" class="tf-fs-mask" @click.self="fullscreenInput = false">
      <div class="tf-fs-card">
        <div class="tf-fs-head">
          <h3>发表评论</h3>
          <button class="tf-close" @click="fullscreenInput = false">×</button>
        </div>
        <div class="tf-fs-body">
          <InlineCommentEditor
            ref="fullscreenEditorRef"
            v-model="commentDraft"
            class="tf-fs-textarea"
            placeholder="写下你的评论… Ctrl+Enter 发送"
            :maxlength="2000"
            @submit="submitComment" />
          <div class="tf-fs-tools">
            <button class="tf-icon-btn" title="表情 / 表情包" @click="showCommentEmoji = !showCommentEmoji">😊</button>
            <FileUploader v-model="commentAttachments" :max-docs="0" />
            <button class="tf-btn" :disabled="commentSubmitting || !commentDraft.trim()" @click="submitComment">
              {{ commentSubmitting ? '发送中…' : '发送' }}
            </button>
          </div>
          <div v-if="showCommentEmoji" class="tf-fs-picker">
            <EmojiStickerPicker @select="onEmojiSelect" @close="showCommentEmoji = false" />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';

import TeacherNavHeader from '$vtj/vue/TeacherNavHeader.vue';
import ModerationReasonDialog from '@/components/forum/ModerationReasonDialog.vue';
import InlineCommentEditor from '@/components/forum/InlineCommentEditor.vue';
import UserBadge from '@/components/forum/UserBadge.vue';
import ForumContent from '@/components/forum/ForumContent.vue';
import AttachmentList from '@/components/forum/AttachmentList.vue';
import { titleColorValue } from '@/components/forum/titleColors';
import { createForumComment } from '@/modules/community/api';
import { toggleForumPostLike, toggleForumFavorite, fetchForumPostDetail } from '@/modules/community/api';
import {
  fetchForumComments,
  toggleForumCommentLike,
  toggleForumCommentFavorite,
  reportForumTarget
} from '@/modules/community/api';
import { fetchMyForumFavorites, fetchMyForumLikes } from '@/modules/community/api';
import FileUploader from '@/components/forum/FileUploader.vue';
import PostComposer from '@/components/forum/PostComposerV2.vue';
import type { PostDraft } from '@/components/forum/PostComposer.vue';
import { pinCountdown, pinTitle } from '@/components/forum/pinCountdown';
import { fetchMyForumDraft, saveMyForumDraft } from '@/modules/community/api';
import EmojiStickerPicker from '@/components/forum/EmojiStickerPicker.vue';
import {
  createForumPostWithVisibility,
  fetchForumPosts,
  fetchForumStats,
  fetchMyForumPosts
} from '@/modules/community/api';
import {
  teacherForumApi,
  type ModerationComment,
  type ModerationPost
} from '@/modules/community/moderationApi';

const posts = ref<ModerationPost[]>([]);
const comments = ref<ModerationComment[]>([]);
const commentSort = ref<'time' | 'likes' | 'replies'>('time');
const commentOrder = ref<'desc' | 'asc'>('desc');
const detail = ref<ModerationPost | null>(null);
const loading = ref(false);
const keyword = ref('');
const className = ref('');
const dateFrom = ref('');
const dateTo = ref('');
const classOptions = ref<string[]>([]);
const teacherClasses = ref<string[]>([]);
const canModerate = ref(true);
const commentDraft = ref('');
const commentSubmitting = ref(false);

// P3-07：侧栏三卡 + 发帖弹窗
const hotPosts = ref<any[]>([]);
const hotIsWeek = ref(false);
const stats = reactive({ posts: 0, users: 0, online: 0 });
const myPosts = ref<any[]>([]);
// D'：查看更多
const hotAll = ref<any[]>([]);
const hotFrom = ref(new Date().toISOString().slice(0, 10));
const hotTo = ref(new Date().toISOString().slice(0, 10));
const showHotAll = ref(false);
const hotAllLoading = ref(false);
const myAll = ref<any[]>([]);
const myKeyword = ref('');
const showMyAll = ref(false);
const myAllLoading = ref(false);
const postForm = reactive({
  visible: false,
  submitting: false,
  savingDraft: false
});
const postDraftInitial = ref<Partial<PostDraft> | null>(null);
const commentAttachments = ref<any[]>([]);
const showCommentEmoji = ref(false);
const fullscreenInput = ref(false);

// T4：我的收藏 / 我的喜欢
const favVisible = ref(false);
const favTab = ref<'favorites' | 'likes'>('favorites');
const favList = ref<any[]>([]);
const favLoading = ref(false);
const commentStickers = ref<any[]>([]);
const replyTarget = ref<any>(null);
const commentEditorRef = ref<any>(null);
const fullscreenEditorRef = ref<any>(null);
const onEmojiSelect = (p: { value: string; type?: string; name?: string }) => {
  if (p.type === 'sticker') {
    const att = { name: p.name || '表情包', url: p.value, size: 0, type: 'image' };
    commentStickers.value.push(att);
    (fullscreenInput.value ? fullscreenEditorRef : commentEditorRef).value?.insertAttachment(att);
  } else {
    (fullscreenInput.value ? fullscreenEditorRef : commentEditorRef).value?.insertText(p.value);
  }
  showCommentEmoji.value = false;
};

const reasonDialog = reactive({
  visible: false,
  title: '',
  submitting: false,
  action: '' as 'post' | 'comment',
  targetId: 0
});

// 置顶时长（2026-11-15）：与管理端同一套 1/3/7/30/永久，0 = 永久
const PIN_DAY_OPTIONS = [
  { value: 1, label: '1 天' },
  { value: 3, label: '3 天' },
  { value: 7, label: '7 天' },
  { value: 30, label: '30 天' },
  { value: 0, label: '永久' }
];
const pinDialog = reactive({
  open: false,
  days: 7,
  submitting: false,
  target: null as ModerationPost | null
});

function closePin() {
  pinDialog.open = false;
  pinDialog.target = null;
}

/** 已置顶的帖子直接取消；未置顶的先选时长 */
function openPin(post: ModerationPost) {
  if (post.isTop) {
    void applyPin(post, false);
    return;
  }
  pinDialog.target = post;
  pinDialog.days = 7;
  pinDialog.open = true;
}

async function applyPin(post: ModerationPost, pinned: boolean, days?: number): Promise<boolean> {
  try {
    const res = await teacherForumApi.pinPost(post.id, pinned, days);
    post.isTop = res.isTop;
    post.pinUntil = res.pinUntil;
    if (detail.value && detail.value.id === post.id) {
      detail.value.isTop = res.isTop;
      detail.value.pinUntil = res.pinUntil;
    }
    ElMessage.success(
      pinned ? (days && days > 0 ? `已置顶 ${days} 天` : '已永久置顶') : '已取消置顶'
    );
    await loadPosts();
    return true;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '置顶失败');
    return false;
  }
}

async function submitPin() {
  if (!pinDialog.target) return;
  pinDialog.submitting = true;
  try {
    const ok = await applyPin(pinDialog.target, true, pinDialog.days);
    if (ok) closePin();
  } finally {
    pinDialog.submitting = false;
  }
}

const statusLabel = (status: string) =>
  ({ NORMAL: '正常', BLOCKED: '待复核隐藏', DELETED: '已删除' } as Record<string, string>)[status] ||
  status;

/**
 * 列表正文摘要（2026-11-03）：收藏/喜欢/热门/我的帖子 弹窗此前只显示标题。
 * 后端已带 200 字 content，这里去表情包占位符 + 压平空白后截 120 字。
 */
const excerptOf = (post: any): string => {
  const raw = String(post?.content ?? post?.excerpt ?? '');
  const text = raw
    // 富文本正文先去掉标签再截断
    .replace(/<[^>]+>/g, ' ')
    .replace(/\[\[sticker:[^\]]+\]\]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  if (!text) {
    const atts = Array.isArray(post?.attachments) ? post.attachments : [];
    const names = atts.map((a: any) => String(a?.name || a?.url || '').toLowerCase()).join(' ');
    const hasVideo = /\.(mp4|webm|mov)(\?|$)/.test(names);
    const hasImage = /\.(png|jpe?g|gif|webp)(\?|$)/.test(names) || atts.some((a: any) => /image\//.test(String(a?.type || '')));
    const hasFile = atts.length > 0 && !hasVideo && !hasImage;
    const kinds = [hasImage ? '图片' : '', hasVideo ? '视频' : '', hasFile ? '文件' : ''].filter(Boolean);
    return kinds.length ? `[${kinds.join(' / ')}] 点击查看内容` : '';
  }
  return text.length > 120 ? `${text.slice(0, 120)}…` : text;
};

const openPostForm = () => {
  postDraftInitial.value = null;
  postForm.visible = true;
  fetchMyForumDraft()
    .then((draft) => {
      if (!draft) return;
      postDraftInitial.value = {
        title: draft.title,
        content: draft.content,
        attachments: draft.attachments,
        visibility: draft.visibility,
        visibleClasses: draft.visibleClasses,
        isTop: draft.isTop
      };
      ElMessage.info('已载入上次保存的草稿');
    })
    .catch(() => { /* 草稿读取失败不阻塞发帖 */ });
};

const loadSideCards = async () => {
  try {
    const today = new Date().toISOString().slice(0, 10);
    const weekAgo = new Date(Date.now() - 6 * 86400000).toISOString().slice(0, 10);
    const hot: any = await fetchForumPosts({
      sort: 'hot', dateFrom: today, dateTo: today, limit: 5
    } as any);
    let list = (hot && hot.posts) || [];
    hotIsWeek.value = false;
    if (list.length < 5) {
      // B2：当天不足 5 条时用最近 7 天补足
      const week: any = await fetchForumPosts({
        sort: 'hot', dateFrom: weekAgo, dateTo: today, limit: 5
      } as any);
      const merged = [...list];
      for (const item of ((week && week.posts) || [])) {
        if (merged.length >= 5) break;
        if (!merged.some((x: any) => x.id === item.id)) merged.push(item);
      }
      list = merged;
      hotIsWeek.value = list.length > 0;
    }
    hotPosts.value = list.slice(0, 5);
  } catch (e) { hotPosts.value = []; }
  try {
    const s: any = await fetchForumStats();
    if (s) { stats.posts = s.posts || 0; stats.users = s.users || 0; stats.online = s.online || 0; }
  } catch (e) { /* 忽略 */ }
  try {
    const mine: any = await fetchMyForumPosts({ limit: 5 });
    myPosts.value = (mine && mine.posts) || [];
  } catch (e) { myPosts.value = []; }
};

const submitPost = async (payload: PostDraft) => {
  postForm.submitting = true;
  try {
    const created: any = await createForumPostWithVisibility({
      title: payload.title,
      content: payload.content,
      visibility: payload.visibility,
      attachments: payload.attachments,
      visibleClasses: payload.visibility === 'CLASSES' ? payload.visibleClasses : undefined,
      contentFormat: payload.contentFormat,
      // v4：AI 标题开关与「标题是否原样来自模型」
      aiTitleEnabled: payload.aiTitleEnabled !== false,
      titleFromAi: Boolean(payload.titleFromAi)
    });
    // 2026-11-15：create_post 不接受 is_top，置顶走教师端置顶接口（支持 1/3/7/30/永久）
    if (payload.isTop && created?.id) {
      const days = payload.pinDays ?? 7;
      await teacherForumApi.pinPost(created.id, true, days);
      ElMessage.success(days > 0 ? `发布成功，已置顶 ${days} 天` : '发布成功，已永久置顶');
    } else {
      ElMessage.success('发布成功');
    }
    postForm.visible = false;
    postDraftInitial.value = null;
    await Promise.all([loadPosts(), loadSideCards()]);
  } catch (e: any) {
    ElMessage.error(e && e.message ? e.message : '发布失败');
  } finally {
    postForm.submitting = false;
  }
};

const savePostDraft = async (payload: PostDraft) => {
  postForm.savingDraft = true;
  try {
    await saveMyForumDraft({
      title: payload.title,
      content: payload.content,
      attachments: payload.attachments,
      visibility: payload.visibility,
      visible_classes: payload.visibleClasses,
      is_top: payload.isTop,
      ai_title_enabled: payload.aiTitleEnabled !== false
    });
    ElMessage.success('已保存到草稿箱');
  } catch (e: any) {
    ElMessage.error(e && e.message ? e.message : '保存草稿失败');
  } finally {
    postForm.savingDraft = false;
  }
};

/** 喜欢（爱心）：复用 /api/forum/posts/{id}/like */
const toggleLike = async (post: any) => {
  try {
    const r: any = await toggleForumPostLike(post.id);
    if (r) { post.liked = r.liked; post.likeCount = r.likeCount; }
  } catch (e) { /* 静默 */ }
};

/** 收藏（五角星）：复用 /api/forum/posts/{id}/favorite */
const toggleFavorite = async (post: any) => {
  try {
    const r: any = await toggleForumFavorite(post.id);
    if (r) { post.favorited = r.favorited; post.favoriteCount = r.favoriteCount; }
  } catch (e) { /* 静默 */ }
};

/** T4：打开收藏/喜欢弹窗并拉数据 */
const openFav = async (tab: 'favorites' | 'likes') => {
  favTab.value = tab;
  favVisible.value = true;
  await loadFavTab();
};
const loadFavTab = async () => {
  favLoading.value = true;
  try {
    const res: any = favTab.value === 'favorites'
      ? await fetchMyForumFavorites(20, 0)
      : await fetchMyForumLikes(20, 0);
    favList.value = (res && res.posts) || [];
  } catch (e) {
    favList.value = [];
  } finally {
    favLoading.value = false;
  }
};

const formatDateTime = (v?: string | null) =>
  v ? String(v).replace('T', ' ').slice(0, 16) : '';

const commentLike = async (c: any) => {
  try {
    const r = await toggleForumCommentLike(c.id);
    c.liked = r.liked;
    c.likeCount = r.likeCount;
  } catch (e) {
    /* 静默 */
  }
};

const commentFavorite = async (c: any) => {
  try {
    const r = await toggleForumCommentFavorite(c.id);
    c.favorited = r.favorited;
    c.favoriteCount = r.favoriteCount;
  } catch (e) {
    /* 静默 */
  }
};

const commentReport = async (c: any) => {
  try {
    await reportForumTarget({
      targetType: 'COMMENT',
      targetId: c.id,
      reasonCode: 'other',
      reasonText: '教师举报评论'
    });
    ElMessage.success('已举报，等待管理员处理');
  } catch (e) {
    ElMessage.error('举报失败');
  }
};

const detailPostLike = async () => {
  if (!detail.value) return;
  try {
    const r = await toggleForumPostLike(detail.value.id);
    detail.value.liked = r.liked;
    detail.value.likeCount = r.likeCount;
  } catch (e) {
    ElMessage.error('点赞失败');
  }
};

const detailPostFavorite = async () => {
  if (!detail.value) return;
  try {
    const r = await toggleForumFavorite(detail.value.id);
    detail.value.favorited = r.favorited;
    detail.value.favoriteCount = r.favoriteCount;
  } catch (e) {
    ElMessage.error('收藏失败');
  }
};

const currentUserId = () => {
  const auth = (window as any).__VTJ_AUTH__;
  const info = auth && auth.parseUserInfo ? auth.parseUserInfo() : null;
  return info && info.userId ? info.userId : null;
};

const canDeleteOwnComment = (c: any) => {
  const uid = currentUserId();
  return !!(uid && c.user && c.user.id === uid);
};

const deleteOwnComment = async (c: any) => {
  if (!window.confirm('确定删除这条评论？')) return;
  try {
    const auth = (window as any).__VTJ_AUTH__;
    const r = await auth.apiFetch('/api/forum/comments/' + c.id, { method: 'DELETE' });
    if (r.ok) {
      ElMessage.success('评论已删除');
      if (detail.value) await loadComments(detail.value.id);
    } else {
      ElMessage.error('删除失败');
    }
  } catch (e) {
    ElMessage.error('删除失败');
  }
};

watch(commentAttachments, (next, prev) => {
  if (!next || !prev || next.length <= prev.length) return;
  for (const att of next.slice(prev.length)) {
    (fullscreenInput.value ? fullscreenEditorRef : commentEditorRef).value?.insertAttachment(att);
  }
});

const startReplyComment = (c: any) => {
  replyTarget.value = c;
  showCommentEmoji.value = false;
};

const submitComment = async () => {
  const text = commentDraft.value.trim();
  if (!text || !detail.value) return;
  commentSubmitting.value = true;
  try {
    const allAttachments = [...(commentAttachments.value || []), ...commentStickers.value];
    await createForumComment(detail.value.id, {
      content: text,
      attachments: allAttachments,
      parentCommentId: replyTarget.value?.id || null
    });
    ElMessage.success(replyTarget.value ? '回复已发送' : '评论已发送');
    commentDraft.value = '';
    commentAttachments.value = [];
    commentStickers.value = [];
    replyTarget.value = null;
    await openPost(detail.value);
  } catch (e: any) {
    ElMessage.error(e && e.message ? e.message : '评论失败');
  } finally {
    commentSubmitting.value = false;
  }
};

const openHotAll = async () => {
  showHotAll.value = true;
  hotAllLoading.value = true;
  try {
    const res: any = await fetchForumPosts({
      sortBy: 'likes', order: 'desc',
      dateFrom: hotFrom.value || undefined,
      dateTo: hotTo.value || undefined,
      limit: 100
    });
    hotAll.value = (res && res.posts) || [];
  } catch (e) { hotAll.value = []; } finally { hotAllLoading.value = false; }
};
const openMyAll = async () => {
  showMyAll.value = true;
  myAllLoading.value = true;
  try {
    const res: any = await fetchMyForumPosts({
      limit: 50, offset: 0, keyword: myKeyword.value || undefined
    });
    myAll.value = (res && res.posts) || [];
  } catch (e) { myAll.value = []; } finally { myAllLoading.value = false; }
};

/** 一键清空筛选条件（2026-11-03）：关键词 / 日期区间 / 班级，然后重新加载 */
const resetFilters = async () => {
  keyword.value = '';
  dateFrom.value = '';
  dateTo.value = '';
  className.value = '';
  await loadPosts();
};

const loadPosts = async () => {
  loading.value = true;
  try {
    const data = await teacherForumApi.posts({
      keyword: keyword.value || undefined,
      class_name: className.value || undefined,
      dateFrom: dateFrom.value || undefined,
      dateTo: dateTo.value || undefined,
      limit: 50
    });
    posts.value = data.items;
    teacherClasses.value = data.teacherClasses || [];
    canModerate.value = data.canModerate !== false;
    const names = new Set<string>();
    data.items.forEach((item) => {
      if (item.authorClass) names.add(item.authorClass);
    });
    classOptions.value = [...names];
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '加载失败');
  } finally {
    loading.value = false;
  }
};

const loadComments = async (postId: number) => {
  try {
    const [teacherData, studentData] = await Promise.all([
      teacherForumApi.comments(postId).catch(() => ({ items: [] })),
      fetchForumComments(postId, {
        limit: 100,
        sortBy: commentSort.value,
        order: commentOrder.value
      }).catch(() => ({ comments: [] }))
    ]);
    const interMap = new Map<number, any>();
    for (const c of (studentData as any).comments || []) interMap.set(c.id, c);
    const list = ((teacherData as any).items || []).map((c: any) => ({
      ...c,
      ...(interMap.get(c.id) || {})
    }));
    const dir = commentOrder.value === 'asc' ? 1 : -1;
    list.sort((a: any, b: any) => {
      let av = 0;
      let bv = 0;
      if (commentSort.value === 'likes') {
        av = a.likeCount || 0;
        bv = b.likeCount || 0;
      } else if (commentSort.value === 'replies') {
        av = a.replyCount || 0;
        bv = b.replyCount || 0;
      } else {
        av = a.createTime ? new Date(a.createTime).getTime() : 0;
        bv = b.createTime ? new Date(b.createTime).getTime() : 0;
      }
      return (av - bv) * dir;
    });
    comments.value = list;
  } catch (e) {
    comments.value = [];
  }
};

const setCommentSort = async (key: 'time' | 'likes' | 'replies') => {
  commentSort.value = key;
  if (detail.value) await loadComments(detail.value.id);
};

const toggleCommentOrder = async () => {
  commentOrder.value = commentOrder.value === 'desc' ? 'asc' : 'desc';
  if (detail.value) await loadComments(detail.value.id);
};

const openPost = async (post: ModerationPost) => {
  detail.value = post;
  try {
    const postDetail = await fetchForumPostDetail(post.id).catch(() => null);
    if (postDetail) detail.value = { ...post, ...(postDetail as any) };
    await loadComments(post.id);
  } catch (e) {
    comments.value = [];
  }
};

const askHidePost = (post: ModerationPost) => {
  Object.assign(reasonDialog, {
    visible: true,
    title: `隐藏帖子：${post.title}`,
    action: 'post',
    targetId: post.id,
    submitting: false
  });
};

const askHideComment = (comment: ModerationComment) => {
  Object.assign(reasonDialog, {
    visible: true,
    title: '隐藏评论',
    action: 'comment',
    targetId: comment.id,
    submitting: false
  });
};

const submitReason = async (reason: string) => {
  reasonDialog.submitting = true;
  try {
    if (reasonDialog.action === 'post') {
      await teacherForumApi.hidePost(reasonDialog.targetId, reason);
    } else {
      await teacherForumApi.hideComment(reasonDialog.targetId, reason);
    }
    ElMessage.success('已提交管理员复核');
    reasonDialog.visible = false;
    detail.value = null;
    await loadPosts();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '操作失败');
  } finally {
    reasonDialog.submitting = false;
  }
};

onMounted(loadSideCards);
onMounted(loadPosts);

/**
 * 关闭「最上层」弹窗（2026-11-03）：帖子详情(二级) 先关，再关热门/我的/收藏(一级)。
 * 与模板里的 tf-modal-l1 / tf-modal-l2 层级保持一致。
 */
function closeTopModal() {
  if (detail.value) {
    detail.value = null;
    return;
  }
  if (favVisible.value) {
    favVisible.value = false;
    return;
  }
  if (showHotAll.value) {
    showHotAll.value = false;
    return;
  }
  if (showMyAll.value) {
    showMyAll.value = false;
  }
}

function onGlobalKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') closeTopModal();
}

onMounted(() => window.addEventListener('keydown', onGlobalKeydown));
onBeforeUnmount(() => window.removeEventListener('keydown', onGlobalKeydown));

</script>

<style scoped>
.tf-page { min-height: 100vh; background: #f5f7fb; 
  height: 100vh;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.tf-main { max-width: 1080px; margin: 0 auto; padding: 24px; }
.tf-head h1 { margin: 0 0 6px; color: #1a2b5f; }
.tf-sub { margin: 0 0 16px; color: #6b7896; font-size: 13px; }
/* 三层吸顶：导航（TeacherLayout）→ 标题行 → 筛选栏 */
.tf-head { position: static; background: #f5f7fb;
  padding: 4px 0 10px; box-shadow: 0 8px 8px -10px rgba(15,23,42,.3); }
.tf-filters { position: static;
  display: flex; gap: 8px; margin-bottom: 0; background: #f5f7fb;
  padding: 8px 0 12px; box-shadow: 0 8px 8px -10px rgba(15,23,42,.3); }
.tf-filters input, .tf-filters select {
  padding: 8px 10px; border: 1px solid #d9e1ee; border-radius: 8px; font-size: 13px;
}
.tf-btn { border: none; border-radius: 8px; background: #1a365d; color: #fff; padding: 8px 16px; cursor: pointer; }
.tf-list { display: flex; flex-direction: column; gap: 12px; }
.tf-card { background: #fff; border-radius: 12px; padding: 16px; box-shadow: 0 2px 10px rgba(26,43,95,.05); }
.tf-card-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.tf-title { font-weight: 700; color: #1a2b5f; }
.tf-meta { color: #8a94ad; font-size: 12px; }
.tf-status { font-size: 11px; padding: 2px 7px; border-radius: 10px; background: #eef3fb; color: #3b5b8c; }
.tf-status.st-BLOCKED { background: #fff4e5; color: #b45309; }
.tf-status.st-DELETED { background: #fee2e2; color: #b91c1c; }
.tf-content { color: #3b4a6b; font-size: 14px; line-height: 1.6; white-space: pre-wrap; }
.tf-actions { display: flex; gap: 8px; margin-top: 10px; }
.tf-link, .tf-danger { border: none; background: none; cursor: pointer; font-size: 13px; padding: 0; }
.tf-link { color: #1a365d; }
.tf-danger { color: #c41e3a; }
.tf-danger.small { font-size: 12px; }
.tf-empty { color: #8a94ad; text-align: center; padding: 30px; }
.tf-warn { background: #fff7e6; color: #b45309; border: 1px solid #fbe0b0; border-radius: 8px; padding: 10px 12px; font-size: 13px; margin: 0 0 14px; }
/* 置顶（2026-11-15）：列表徽标 + 时长弹窗 */
.tf-pin-badge { font-size: 11px; padding: 2px 8px; border-radius: 10px; background: #fff2d9; color: #b45309; border: 1px solid #f7ddb0; }
.tf-pin-in-detail { margin: 0 0 8px; display: inline-block; }
.tf-pin-card { width: 420px; max-width: 92vw; }
.tf-pin-tip { margin: 4px 0 14px; font-size: 13px; color: #8a94ad; line-height: 1.6; }
.tf-pin-days { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
.tf-pin-days button { border: 1px solid #e6ebf3; background: #fff; border-radius: 8px; padding: 6px 14px; font-size: 13px; color: #475569; cursor: pointer; transition: all .15s; }
.tf-pin-days button.on { border-color: #1a365d; color: #1a365d; background: #f2f7fc; font-weight: 600; }
.tf-pin-ft { display: flex; justify-content: flex-end; gap: 10px; }
.tf-pin-ft .tf-btn.tf-btn-primary { background: #1a365d; color: #fff; }
.tf-modal { position: fixed; inset: 0; z-index: 9000; background: rgba(8,12,24,.45); display: flex; align-items: center; justify-content: center; padding: 20px; }
.tf-modal-card { position: relative; display: flex; flex-direction: column; width: min(720px, 94vw); max-height: 86vh; overflow: hidden; background: #fff; border-radius: 14px; padding: 22px; }
.tf-close { position: absolute; top: 8px; right: 12px; border: none; background: none; font-size: 22px; color: #8a94ad; cursor: pointer; }
.tf-modal-card h3 { margin: 20px 0 4px; font-size: 15px; color: #1a2b5f; }
.tf-modal-card > h2 { margin: 0 0 6px; }
/* 评论布局：首行「头像 昵称 班级 … 隐藏评论」，正文与附件缩进对齐昵称 */
.tf-comment {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  column-gap: 10px;
  row-gap: 6px;
  border-top: 1px solid #eef1f7;
  padding: 14px 0;
}
.tf-comment > .tf-danger { order: 1; margin-left: auto; }
.tf-comment > p,
.tf-comment :deep(.attachment-list) {
  order: 2;
  flex: 0 0 100%;
  box-sizing: border-box;
  padding-left: 38px;   /* 28px 头像 + 10px 间距 */
  margin: 0;
  line-height: 1.6;
  color: #3b4a6b;
  font-size: 14px;
}
/* P3-07：两列布局 + 侧栏三卡 + 发帖弹窗 */
.tf-main { display: grid; grid-template-columns: 1fr 300px; gap: 20px; align-items: start; }
/* 2026-10-31：左列表独立滚动 */
.tf-left { min-width: 0; height: 100%; overflow-y: auto;
  overscroll-behavior: contain; padding-right: 6px; }
.tf-head-row { display: flex; align-items: center; gap: 12px; flex-wrap: nowrap; }
.tf-post-btn { padding: 10px 18px; border: none; border-radius: 10px; background: #c41e3a; color: #fff; font-size: 14px; font-weight: 600; cursor: pointer; }
/* 右侧三卡固定：与学生端 PC 右栏同款做法（sticky + align-self:start） */
.tf-side {
  display: flex;
  flex-direction: column;
  gap: 14px;
  position: sticky;
  top: 16px;
  align-self: start;
  max-height: calc(100vh - 32px);
  overflow-y: auto;
  overscroll-behavior: contain;
}
.tf-mini-card { background: #fff; border-radius: 14px; padding: 14px 16px; box-shadow: 0 2px 12px rgba(15,23,42,.06); }
.tf-mini-card h3 { margin: 0 0 10px; font-size: 15px; color: #1a2b5f; }
.tf-mini-card ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.tf-mini-card li { display: flex; justify-content: space-between; gap: 8px; font-size: 13px; cursor: pointer; }
.tf-mini-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tf-mini-num { color: #94a3b8; flex: 0 0 auto; }
.tf-mini-empty { color: #94a3b8; font-size: 13px; margin: 0; }
.tf-stats { display: flex; gap: 16px; }
.tf-stats div { display: flex; flex-direction: column; align-items: center; }
.tf-stats b { font-size: 18px; color: #c41e3a; }
.tf-stats span { font-size: 12px; color: #94a3b8; }
.tf-modal { position: fixed; inset: 0; background: rgba(15,23,42,.45); display: flex; align-items: center; justify-content: center; z-index: 2200; }
/* 弹窗分层（2026-11-03）：一级列表（热门/我的/收藏）< 二级帖子详情。
 * 本文件里 .tf-modal 有两处定义，后者会覆盖前者的 z-index；层级必须写在最后并提权，
 * 否则同层里详情会被列表弹窗盖住。 */
.tf-modal.tf-modal-l1 { z-index: 2200; }
.tf-modal.tf-modal-l2 { z-index: 2400; }
.tf-modal-card { width: 560px; max-width: 92vw; background: #fff; border-radius: 16px; padding: 20px; display: flex; flex-direction: column; gap: 12px; }
.tf-modal-card h3 { margin: 0; font-size: 17px; color: #1a2b5f; }
.tf-input, .tf-textarea, .tf-select { width: 100%; padding: 10px 12px; border: 1px solid #e3e8ef; border-radius: 10px; font-size: 14px; box-sizing: border-box; }
.tf-color-row, .tf-visibility { display: flex; align-items: center; gap: 10px; font-size: 13px; color: #475569; }
.tf-label { color: #1a2b5f; font-weight: 600; }
.tf-classes { display: flex; flex-wrap: wrap; gap: 8px; }
.tf-class-chip { display: inline-flex; align-items: center; gap: 4px; font-size: 13px; }
.tf-modal-actions { display: flex; justify-content: flex-end; gap: 10px; }
.tf-btn.ghost { background: #fff; color: #475569; border: 1px solid #e3e8ef; }
.tf-modal-scroll { flex: 1 1 auto; overflow-y: auto; min-height: 0; padding-right: 4px; }
.tf-card-clickable { cursor: pointer; }
.tf-card-clickable:hover { background: #fafbfe; }
.tf-comment-input { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-top:14px; padding-top:12px; border-top:1px solid #eef1f6; }
/* 输入框独占一行；工具与发送在第二行 */
.tf-comment-textarea { flex:1 0 100%; min-width:0; height:40px; min-height:40px; padding:8px 12px; border:1px solid #e3e8ef; border-radius:10px; font-size:14px; resize:vertical; }
.tf-upload-row { display: flex; flex-direction: column; gap: 6px; }
.tf-icon-btn { height: 40px; width: 40px; border: 1px solid #e3e8ef; border-radius: 10px; background: #fff; cursor: pointer; flex: 0 0 auto; }
.tf-comment-input .tf-btn { height: 40px; margin-left: auto; }
/* FileUploader 内部元素，需 :deep() 穿透 scoped（依赖 .fu-add 类名） */
.tf-comment-input :deep(.fu-add) { width: 36px; height: 36px; padding: 0; border-radius: 50%; font-size: 0; }
.tf-comment-input :deep(.fu-add::before) { content: '+'; font-size: 18px; line-height: 1; color: #1a2b5f; }
.tf-comment-input :deep(.fu-add span) { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
.tf-comment-input :deep(.fu-thumb) { width: 40px; height: 40px; }
.tf-comment-uploader { flex: 0 0 auto; }
.tf-emoji-pop { position: absolute; bottom: 64px; left: 12px; z-index: 20; background: #fff; border: 1px solid #eef1f6; border-radius: 12px; box-shadow: 0 8px 24px rgba(15,23,42,.12); }
.tf-ico { display:inline-flex; align-items:center; gap:4px; padding:6px 10px; border:1px solid #e3e8ef;
  border-radius:8px; background:#fff; color:#6b7280; font-size:13px; cursor:pointer; }
.tf-ico:hover { background:#f7f9fc; }
.tf-ico.on { color:#c41e3a; border-color:#f0c4cc; background:#fff5f7; }
.tf-date { height: 40px; padding: 0 10px; border: 1px solid #e3e8ef; border-radius: 10px; font-size: 13px; color: #475569; }
.tf-tilde { color: #94a3b8; }
.tf-head-actions { display: flex; align-items: center; gap: 10px; }
.tf-fav-tabs { display: flex; gap: 8px; margin: 10px 0 14px; }
.tf-fav-tab { padding: 8px 16px; border-radius: 999px; border: 1px solid #e3e8ef; background: #fff; color: #475569; font-size: 13px; cursor: pointer; }
.tf-fav-tab.on { background: #fdf2f4; border-color: #f0c4cc; color: #c41e3a; font-weight: 600; }
.tf-fav-list { max-height: 380px; overflow-y: auto; }
.tf-fav-item { display: grid; grid-template-columns: 1fr auto; grid-template-areas: "title num" "excerpt excerpt"; align-items: center; gap: 2px 12px; padding: 10px 8px; border-radius: 10px; cursor: pointer; }
.tf-fav-item:hover { background: #f7f9fc; }
.tf-fav-title { grid-area: title; font-size: 14px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* 列表正文摘要（2026-11-03）：2 行截断，占满第二行 */
.tf-fav-excerpt {
  grid-area: excerpt;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: 12px;
  line-height: 1.5;
  color: #6b7896;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.tf-fav-num { grid-area: num; color: #94a3b8; font-size: 12px; flex: 0 0 auto; }
/* 单个五角星入口，避免窄屏换行 */
.tf-star-btn { width: 36px; height: 36px; display: inline-flex; align-items: center; justify-content: center;
  border: none; border-radius: 50%; background: transparent; font-size: 20px; line-height: 1; cursor: pointer; }
/* 评论：头部一行 + 正文独立；隐藏按钮靠右，附件 chip 统一换行 */
.tf-comment-head { display: flex; align-items: center; gap: 8px; }
.tf-comment-head .tf-meta { color: #8a94ad; font-size: 12px; }
.tf-comment-hide { margin-left: auto; }
.tf-comment-body { padding-left: 44px; display: flex; flex-direction: column; gap: 6px; }
.tf-comment-body :deep(img) { max-width: 220px; border-radius: 10px; }
/* 2026-11-14：正文内联图片与学生端统一（原 180×140 的一半），覆盖上面的通配 img 规则 */
.tf-comment-body :deep(.forum-inline-img) { max-width: 90px; max-height: 70px; }
.tf-comment { display: block; }
.tf-nav-sticky { position: sticky; top: 0; z-index: 100; }
/* 标题行 + 筛选栏合并为一层吸顶，中间不留缝 */
.tf-topbar { position: sticky; top: var(--tf-nav-h, 56px); z-index: 30;
  background: #f5f7fb; padding: 4px 0 12px;
  box-shadow: 0 8px 10px -12px rgba(15,23,42,.45); }
.tf-head { margin: 0; padding-bottom: 6px; }
.tf-sub { margin: 0 0 10px; }
.tf-filters { margin-bottom: 0; }
.tf-mini-more { margin: 8px 0 0; font-size: 12px; color: #c41e3a; cursor: pointer; text-align: right; }
/* 2026-10-31：与导航「工作台」左对齐（实测 186px），左右留白对称，控件等比缩小 */
.tf-page { --tf-gutter: 185px; }
.tf-topbar { position: sticky; top: 56px; z-index: 30; background: #f5f7fb;
  padding: 8px var(--tf-gutter) 6px; box-shadow: 0 8px 10px -12px rgba(15,23,42,.35); }
.tf-head { margin: 0; }
.tf-head-row { display: flex; align-items: center; gap: 10px; flex-wrap: nowrap; }
.tf-head-row h1 { margin: 0; font-size: 26px; line-height: 38px; white-space: nowrap; flex: 0 0 auto; }
.tf-head-row .tf-filters { flex: 1 1 auto; min-width: 0; margin: 0;
  display: flex; align-items: center; gap: 8px; flex-wrap: nowrap; }
.tf-head-row .tf-filters input { flex: 1 1 160px; min-width: 120px; height: 38px;
  padding: 0 12px; font-size: 14px; }
.tf-head-row .tf-filters .tf-date { flex: 0 0 auto; width: 132px; height: 38px; padding: 0 8px; font-size: 13px; }
.tf-head-row .tf-filters select { flex: 0 0 auto; height: 38px; width: 128px; font-size: 13px; }
.tf-head-row .tf-filters .tf-btn { flex: 0 0 auto; height: 38px; padding: 0 20px; font-size: 14px; }
.tf-head-actions { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; }
.tf-head-actions .tf-star-btn { width: 38px; height: 38px; font-size: 20px; }
.tf-head-actions .tf-post-btn { height: 38px; padding: 0 22px; font-size: 14px; border-radius: 10px; }
.tf-sub { margin: 4px 0 0; font-size: 12px; color: #6b7896; }
/* 内容区与工具栏同宽同起点：左卡片与「论坛管理」对齐，右卡片右缘与「发布新帖」对齐 */
.tf-page { overflow: hidden; }
.tf-main { width: 100%; max-width: none; margin: 10px 0 0;
  padding: 0 var(--tf-gutter) 16px; box-sizing: border-box;
  height: calc(100vh - 56px - 110px); display: grid;
  grid-template-columns: 1fr 300px; gap: 20px; align-items: start; }
.tf-side { width: 300px; }
/* 2026-12-02：热门/我的帖子“弹窗”放大 1.5 倍（560→840），右侧栏保持原大小 */
.tf-fav-card { width: min(840px, 94vw) !important; max-height: 90vh; }
.tf-fav-card .tf-fav-list { max-height: 68vh; overflow-y: auto; }
@media (max-width: 1500px) {
  .tf-page { --tf-gutter: 120px; }
  .tf-head-row h1 { font-size: 22px; }
  .tf-head-row .tf-filters input { flex: 1 1 120px; min-width: 100px; }
  .tf-head-row .tf-filters .tf-date { width: 118px; }
}
@media (max-width: 1180px) {
  .tf-page { --tf-gutter: 24px; }
  .tf-head-row { flex-wrap: wrap; }
}
/* 2026-10-31：右卡样式与学生端对齐（白卡 + 编号徽章 + 居中红字链接） */
.tf-side .tf-mini-card { background: #fff; border-radius: 16px; padding: 18px 20px;
  box-shadow: 0 2px 12px rgba(26,43,93,.08); }
.tf-side .tf-mini-card h3 { margin: 0 0 12px; font-size: 17px; font-weight: 700; color: #1a2b5f;
  display: flex; align-items: center; gap: 8px; }
.tf-side .tf-mini-card ul { list-style: none; margin: 0; padding: 0; }
.tf-side .right-item { display: flex; align-items: center; gap: 10px; padding: 10px 0;
  border-bottom: 1px solid #f2f4f8; cursor: pointer; }
.tf-side .right-item:hover { background: #fafbfe; }
.tf-side .right-rank { flex: 0 0 auto; width: 22px; height: 22px; border-radius: 6px;
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 700; color: #fff; background: #94a3b8; }
.tf-side .right-rank.rank-1 { background: #ef4444; }
.tf-side .right-rank.rank-2 { background: #f59e0b; }
.tf-side .right-rank.rank-3 { background: #f59e0b; }
.tf-side .right-rank.rank-4, .tf-side .right-rank.rank-5 { background: #94a3b8; }
.tf-side .right-title { flex: 1 1 auto; font-size: 14px; color: #1a2b5f;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tf-side .right-num { flex: 0 0 auto; font-size: 12px; color: #94a3b8; }
.tf-side .tf-mini-more { margin: 12px 0 0; text-align: center; color: #c41e3a;
  font-size: 14px; font-weight: 600; cursor: pointer; }
.tf-side .tf-mini-empty { color: #94a3b8; font-size: 13px; margin: 6px 0; }

/* 2026-11-07：教师端列表作者信息 + 评论操作 */
.tf-fav-author { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #6b7896; }
.tf-fav-avatar { width: 22px; height: 22px; border-radius: 50%; object-fit: cover; }
.tf-fav-avatar-text { display: inline-flex; align-items: center; justify-content: center; background: #eef1f8; color: #1a2b5f; }
.tf-fav-name { font-weight: 600; color: #1a2b5f; }
.tf-fav-date { color: #8a8faa; }
.tf-stats { font-size: 12px; color: #8a8faa; margin: 2px 0 8px; }
.tf-comment-date { font-size: 12px; color: #8a8faa; margin-left: auto; }
.tf-comment-actions { display: flex; align-items: center; gap: 10px; margin-top: 6px; }
.tf-act { border: none; background: transparent; color: #6b7896; font-size: 12px; cursor: pointer; padding: 0; }
.tf-act.on { color: #c41e3a; }
.tf-act-r { font-size: 12px; color: #8a8faa; margin-left: auto; }

.right-excerpt { display: block; font-size: 12px; color: #8a8faa; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }

/* 2026-11-07：右侧「今日热门 / 我的帖子」改为标题一行、摘要一行的学生端同款布局 */
.tf-mini-card li.right-item {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  grid-template-areas:
    'rank title num'
    'rank excerpt excerpt';
  align-items: start;
  column-gap: 8px;
  row-gap: 2px;
}
.right-item .right-rank { grid-area: rank; }
.right-item .right-title { grid-area: title; display: block; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.right-item .right-excerpt {
  grid-area: excerpt;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  white-space: normal;
  font-size: 12px;
  color: #8a8faa;
  line-height: 1.5;
}
.right-item .right-num { grid-area: num; white-space: nowrap; }

/* 2026-11-07：固定高度布局下，右侧「今日热门/我的帖子」独立滚动到底 */
.tf-main {
  align-items: stretch;
  min-height: 0;
}
.tf-left {
  min-height: 0;
}
.tf-side {
  height: 100%;
  max-height: 100%;
  min-height: 0;
  overflow-y: auto;
  padding-bottom: 20px;
  box-sizing: border-box;
}
.tf-side .tf-mini-card:last-child { margin-bottom: 8px; }

/* 2026-11-07：点赞/收藏图标特效 */
@keyframes tf-icon-pop {
  0% { transform: scale(1); }
  35% { transform: scale(1.28); }
  60% { transform: scale(0.94); }
  100% { transform: scale(1); }
}
@keyframes tf-icon-glow {
  0% { box-shadow: 0 0 0 0 rgba(196,30,58,.35); }
  100% { box-shadow: 0 0 0 10px rgba(196,30,58,0); }
}
.tf-ico.on, .tf-act.on { animation: tf-icon-pop .45s ease; }
.tf-ico.on { box-shadow: 0 0 10px rgba(196,30,58,.18); }
.tf-act.on { text-shadow: 0 0 8px rgba(196,30,58,.35); }
.tf-star-btn:hover { transform: scale(1.12) rotate(-6deg); transition: transform .18s ease; }

/* 2026-11-07：教师端帖子详情弹窗放大到 1220×888，评论输入框 95px */
.tf-detail-card {
  width: 1220px;
  max-width: 96vw;
  height: 888px;
  max-height: 92vh;
}
.tf-detail-card .tf-modal-scroll { flex: 1 1 auto; min-height: 0; }
.tf-detail-card .tf-comment-textarea { height: 95px; min-height: 95px; }
/* 2026-11-09：评论输入条参数与全屏输入 */
.tf-comment-input {
  margin: 0 -20px -12px;
  border-radius: 16px;
  gap: 13px;
  padding: 8px 20px;
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  position: relative;
}
.tf-comment-input .tf-comment-box { flex: 1 1 auto; order: 2; }
.tf-comment-input .tf-icon-btn { order: 1; }
.tf-comment-input .tf-comment-uploader { order: 1; }
.tf-comment-input .tf-btn { order: 3; }
.tf-comment-input .tf-comment-textarea {
  flex: 1 1 auto;
  width: 100%;
  height: 40px;
  min-height: 40px;
  max-height: 120px;
  font-size: 14px;
}
.tf-comment-input .tf-icon-btn,
.tf-comment-input .tf-comment-uploader,
.tf-comment-input .tf-btn {
  flex: 0 0 auto;
}
.tf-comment-input .tf-btn { margin-left: auto; }
.tf-comment-input .tf-icon-btn[title="全屏输入"] {
  position: absolute;
  right: 10px;
  top: 6px;
  border: 0;
  background: transparent;
}
.tf-comment-textarea { min-height: 50px; height: 50px; }
.tf-fs-mask { position: fixed; inset: 0; z-index: 9999; background: rgba(12,26,44,.45); display: flex; align-items: center; justify-content: center; }
.tf-fs-card { width: 1220px; max-width: 96vw; height: 888px; max-height: 92vh; background: #fff; border-radius: 16px; display: flex; flex-direction: column; overflow: hidden; }
.tf-fs-head { display: flex; align-items: center; justify-content: space-between; padding: 14px 20px; border-bottom: 1px solid #f0f2f5; }
.tf-fs-head h3 { margin: 0; font-size: 16px; }
.tf-fs-body { flex: 1; display: flex; flex-direction: column; gap: 12px; padding: 16px 20px; overflow-y: auto; }
.tf-fs-textarea { flex: 1; min-height: 300px; border: 1px solid #dfe3ee; border-radius: 12px; padding: 12px 14px; font-size: 14px; resize: vertical; font-family: inherit; }
.tf-fs-tools { display: flex; align-items: center; gap: 13px; }
.tf-fs-tools .tf-btn { margin-left: auto; }
.tf-fs-picker { align-self: flex-start; }
/* 2026-11-09：教师帖子详情顺序与互动 */
.tf-detail-author { display: flex; align-items: center; gap: 8px; margin: 4px 0 10px; }
.tf-detail-author .tf-meta { margin: 0; }
.tf-detail-actions { display: flex; align-items: center; gap: 14px; margin: 10px 0 14px; }
.tf-detail-act { border: 1px solid #e6ebf3; background: #fff; border-radius: 999px; padding: 3px 12px; font-size: 13px; color: #5b6b84; cursor: pointer; }
.tf-detail-act.on { color: #c41e3a; border-color: #f0c4cc; background: #fff5f7; }
.tf-comment-box { position: relative; flex: 1 1 100%; display: flex; }
.tf-comment-box .tf-comment-textarea { flex: 1; width: 100%; }
.tf-fs-btn { z-index: 10; position: absolute; right: 8px; top: 50%; transform: translateY(-50%); border: 0; background: transparent; color: #8a8faa; font-size: 40px; line-height: 1; padding: 0; cursor: pointer; }
.tf-comment-sort { display: flex; align-items: center; gap: 8px; margin: 10px 0 6px; }
.tf-comment-sort button { border: 1px solid #e6ebf3; background: #fff; border-radius: 999px; padding: 3px 12px; font-size: 12px; color: #5b6b84; cursor: pointer; }
.tf-comment-sort button.on { background: #1a365d; border-color: #1a365d; color: #fff; }
.tf-comment-sort .tf-sort-order { margin-left: auto; }
.tf-reply-hint { flex: 1 1 100%; font-size: 12px; color: #5b6b84; display: flex; align-items: center; gap: 8px; }
.tf-reply-cancel { border: 0; background: transparent; color: #c41e3a; cursor: pointer; font-size: 12px; }
.tf-act-danger { color: #c41e3a; }
</style>





