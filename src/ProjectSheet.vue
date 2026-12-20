<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { ArrowUp, Check, ChevronRight, Folder, FolderOpen, FolderPlus } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import { ApiError, type Client, type Directory } from './api'

const props = defineProps<{
  projects: string[]
  chosen: string
  unregistered?: Record<string, string>
  openProject?: Client['openProject']
  browse?: Client['browse']
}>()
const emit = defineEmits<{
  close: []
  select: [string]
  denied: [ApiError]
}>()
const view = ref<'选择工作目录' | '打开目录' | '新建文件夹'>('选择工作目录')
const name = ref('')
const field = ref<HTMLInputElement>()
const saving = ref(false)
const error = ref('')
const current = ref<Directory>()
const loading = ref(false)

async function visit(path?: string) {
  if (!props.browse || loading.value || saving.value) return
  view.value = '打开目录'
  loading.value = true
  error.value = ''
  try {
    current.value = await props.browse(path)
  } catch (e) {
    if (e instanceof ApiError && e.code === 403) return emit('denied', e)
    error.value = e instanceof ApiError ? e.message : '目录加载失败，请重试。'
  } finally {
    loading.value = false
  }
}
function back() {
  error.value = ''
  if (view.value === '新建文件夹') {
    view.value = '打开目录'
  } else {
    view.value = '选择工作目录'
    current.value = undefined
  }
}
function add() {
  error.value = ''
  name.value = ''
  view.value = '新建文件夹'
  nextTick(() => field.value?.focus())
}
function selectProject(project: string) {
  const path = props.unregistered?.[project]
  if (typeof path === 'string') return submit(path)
  emit('select', project)
}
async function submit(path = current.value?.path) {
  if (!props.openProject || !path || saving.value || loading.value) return
  const creating = view.value === '新建文件夹'
  if (creating && !name.value.trim()) return
  saving.value = true
  error.value = ''
  try {
    const result = await props.openProject(path, creating ? name.value.trim() : undefined)
    emit('select', result.name)
  } catch (e) {
    if (e instanceof ApiError && e.code === 403) return emit('denied', e)
    error.value = e instanceof ApiError ? e.message : '注册结果未确认，请重新打开目录。'
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <BottomSheet :title="view" @close="emit('close')">
    <template #actions>
      <button v-if="view === '打开目录' && current" class="icon add" aria-label="新建文件夹"
        :disabled="loading || saving || !openProject" @click="add">
        <FolderPlus />
      </button>
    </template>
    <form v-if="view === '新建文件夹'" @submit.prevent="submit()">
      <label>
        <Folder />
        <input
          ref="field" type="text" v-model="name" maxlength="80"
          aria-label="文件夹名称" placeholder="文件夹名称" autocomplete="off"
          :readonly="saving" @input="error = ''"
        />
      </label>
      <p>在 {{ current?.path }} 下创建文件夹并添加到 Codex。</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" @click="back" :disabled="saving">返回</button>
        <button class="primary" :disabled="saving || !openProject || !name.trim()">
          {{ saving ? '正在创建…' : '创建并选中' }}
        </button>
      </div>
    </form>
    <template v-else-if="view === '打开目录'">
      <div v-if="current" class="path">
        <button class="icon" aria-label="上一级" :disabled="loading || saving || current.path === '~'"
          @click="visit(current.path.slice(0, current.path.lastIndexOf('/')))">
          <ArrowUp />
        </button>
        <span>{{ current.path }}</span>
      </div>
      <p v-if="error" role="alert">{{ error }}</p>
      <section class="directory-options folders" :key="current?.path">
        <p v-if="loading" class="hint">正在读取目录…</p>
        <template v-else-if="current">
          <button v-for="folder in current.directories" :key="folder" :disabled="saving"
            @click="visit(current.path + '/' + folder)">
            <Folder /><span>{{ folder }}</span><ChevronRight />
          </button>
          <p v-if="!current.directories.length" class="hint">没有可见的子目录</p>
        </template>
        <button v-else @click="visit()">重新加载</button>
      </section>
      <div class="actions">
        <button :disabled="loading || saving" @click="back">返回</button>
        <button class="primary" :disabled="loading || saving || !openProject || !current || current.path === '~'"
          @click="submit()">
          {{ saving ? '正在打开…' : '选中此目录' }}
        </button>
      </div>
    </template>
    <section class="directory-options" v-else>
      <button v-if="browse && openProject" class="open" :disabled="saving" @click="visit()">
        <FolderOpen />打开目录
      </button>
      <p v-if="error" role="alert">{{ error }}</p>
      <button
        v-for="p in projects" :key="p" :aria-current="p === chosen"
        :disabled="saving" @click="selectProject(p)"
      >
        <Folder /><span>{{ p }}</span><Check v-if="p === chosen" />
      </button>
    </section>
  </BottomSheet>
</template>
<style scoped>
.open, .add {
  color: var(--accent);
}
.add svg {
  width: 20px;
  height: 20px;
}
.path {
  display: flex;
  align-items: center;
  gap: 6px;
}
.open, .path {
  margin-bottom: 4px;
  border-bottom: 1px solid var(--line);
}
.path span {
  overflow-wrap: anywhere;
  max-height: 4.5em;
  overflow-y: auto;
  font-size: 14px;
  color: var(--muted);
}
.folders {
  height: min(45dvh, 400px);
}
.folders + .actions {
  border-top: 1px solid var(--line);
  padding: 10px 0;
}
form {
  padding: 4px 2px 12px;
  overflow: auto;
}
label {
  height: 42px;
  font-size: 16px;
}
p {
  font-size: 13px;
  color: var(--muted);
  margin: 8px 2px 16px;
  overflow-wrap: anywhere;
}
[role='alert'] {
  color: #a33127;
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}
.actions button {
  min-height: 40px;
  padding-inline: 14px;
}
</style>
