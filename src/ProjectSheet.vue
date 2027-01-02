<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { ArrowUp, Check, ChevronRight, Folder, FolderOpen, FolderPlus, RefreshCw, Trash2 } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import { ApiError, type Client, type Directory, type ProjectOptions, type ProjectTarget } from './api'

const props = defineProps<{
  options: ProjectOptions
  managing: boolean
  syncing: boolean
  syncError: string
  removeProject?: Client['removeProject']
  trash?: Client['trash']
  chosen: string
  openProject?: Client['openProject']
  browse?: Client['browse']
}>()
const emit = defineEmits<{
  close: []
  refresh: []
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
const removing = ref<Directory>()
const unlinking = ref<ProjectTarget & { name: string }>()
const notice = ref('')

function prepareRemoval(name: string) {
  const path = props.options.projectPaths?.[name]
  const projectId = props.options.projectIds?.[name]
  if (typeof path !== 'string' || typeof projectId !== 'string') return
  error.value = notice.value = ''
  unlinking.value = { name, path, projectId }
}
async function confirmRemoval() {
  if (!unlinking.value || !props.removeProject || saving.value) return
  const { name, path, projectId } = unlinking.value
  saving.value = true
  try {
    await props.removeProject({ path, projectId })
    notice.value = '已移除「' + name + '」，文件和聊天记录已保留。'
    unlinking.value = undefined
  } catch (e) {
    if (e instanceof ApiError && e.code === 403) return emit('denied', e)
    error.value = e instanceof ApiError ? e.message : '移除结果未确认，请刷新项目列表核对。'
  } finally {
    saving.value = false
  }
}
async function prepareTrash(project: string) {
  const path = props.options.projectPaths?.[project]
  if (!props.browse || typeof path !== 'string' || loading.value || saving.value) return
  loading.value = true
  error.value = notice.value = ''
  try {
    const folder = await props.browse(path)
    if (!folder.trash || folder.project !== project)
      throw new ApiError('项目已变化，请刷新后重新选择。')
    removing.value = folder
  } catch (e) {
    if (e instanceof ApiError && e.code === 403) return emit('denied', e)
    error.value = e instanceof ApiError ? e.message : '目录加载失败，请重试。'
  } finally {
    loading.value = false
  }
}
async function confirmTrash() {
  const target = removing.value?.trash
  if (!target || !props.trash || saving.value) return
  saving.value = true
  error.value = ''
  try {
    const result = await props.trash(target)
    notice.value = result.warning || target.path + ' 已移到回收站'
    removing.value = current.value = undefined
    view.value = '选择工作目录'
  } catch (e) {
    if (e instanceof ApiError && e.code === 403) return emit('denied', e)
    error.value = e instanceof ApiError ? e.message : '操作结果未确认，请刷新后检查目录。'
  } finally {
    saving.value = false
  }
}

async function visit(path?: string) {
  if (!props.browse || loading.value || saving.value) return
  view.value = '打开目录'
  notice.value = ''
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
  const path = props.options.unregistered?.[project]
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
  <BottomSheet :title="unlinking ? '移除项目' : removing ? '移到回收站' :
    managing && view === '选择工作目录' ? '管理项目' : view" @close="emit('close')">
    <template #actions>
      <button v-if="browse && view === '选择工作目录' && !removing && !unlinking"
        class="icon" aria-label="刷新项目" :disabled="syncing || saving || loading"
        @click="error = notice = ''; emit('refresh')"><RefreshCw /></button>
      <template v-if="view === '打开目录' && current && !removing">
        <button v-if="current.trash && trash" class="icon" aria-label="删除当前目录"
          :disabled="loading || saving" @click="error = ''; removing = current">
          <Trash2 :size="19" />
        </button>
        <button class="icon add" aria-label="新建文件夹"
          :disabled="loading || saving || !openProject" @click="add">
          <FolderPlus />
        </button>
      </template>
    </template>
    <section v-if="unlinking" class="confirm-trash">
      <strong><Folder /><bdi>{{ unlinking.name }}</bdi></strong>
      <p>{{ unlinking.path }}</p>
      <p>从这台主机的 Codex 项目列表中移除。目录、文件和聊天记录都会保留，以后可重新打开目录。</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button :disabled="saving" @click="unlinking = undefined; error = ''">取消</button>
        <button class="primary danger" :disabled="saving || !removeProject || !!error" @click="confirmRemoval">
          {{ saving ? '正在移除…' : '确认移除项目' }}
        </button>
      </div>
    </section>
    <section v-else-if="removing" class="confirm-trash">
      <strong><Folder :size="18" /><bdi>{{ removing.path }}</bdi></strong>
      <p>此目录和里面的所有文件将移到主机回收站。<template v-if="removing.project">同时移除 Codex 项目「{{ removing.project }}」。</template>聊天记录会保留。</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button :disabled="saving" @click="removing = undefined; error = ''">取消</button>
        <button class="primary danger" :disabled="saving || !trash || !!error" @click="confirmTrash">
          {{ saving ? '正在移动…' : '确认移到回收站' }}
        </button>
      </div>
    </section>
    <form v-else-if="view === '新建文件夹'" @submit.prevent="submit()">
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
      <button v-if="browse && openProject" class="open" :disabled="saving || loading" @click="visit()">
        <FolderOpen />打开目录
      </button>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-else-if="notice" role="status">{{ notice }}</p>
      <p v-else-if="syncError" role="alert">{{ syncError }}</p>
      <p v-else-if="managing" class="caption">点项目名筛选会话。「移除」保留文件，垃圾桶会移走整个目录。</p>
      <div v-for="p in options.projects" :key="p" class="project-row">
        <button :aria-label="p" :aria-current="p === chosen" :disabled="loading || saving" @click="selectProject(p)">
          <Folder />
          <span>{{ p }}<small v-if="managing && typeof options.projectPaths?.[p] === 'string'">{{ options.projectPaths[p] }}</small></span>
          <Check v-if="p === chosen" />
        </button>
        <button v-if="removeProject && typeof options.projectIds?.[p] === 'string'" class="remove"
          :aria-label="'移除项目 ' + p" :disabled="loading || saving || syncing" @click="prepareRemoval(p)">
          移除
        </button>
        <button v-if="trash && typeof options.projectPaths?.[p] === 'string'" class="icon"
          :aria-label="'删除目录 ' + p" :disabled="loading || saving" @click="prepareTrash(p)">
          <Trash2 :size="17" />
        </button>
      </div>
      <template v-if="openProject && options.availableDirectories?.length">
        <h3>已有目录 · 点按添加到项目</h3>
        <button v-for="path in options.availableDirectories" :key="path" :disabled="saving || loading"
          :aria-label="'添加已有目录 ' + path" @click="submit(path)">
          <FolderPlus /><span>{{ path }}</span>
        </button>
      </template>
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
.project-row, .confirm-trash strong {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-wrap: anywhere;
}
.project-row button:first-child {
  min-width: 0;
}
.project-row .remove {
  flex: none;
  width: auto;
  color: var(--muted);
  font-size: 13px;
}
.caption, h3 {
  color: var(--muted);
  margin: 8px;
  font-size: 13px;
}
h3 {
  border-top: 1px solid var(--line);
  padding-top: 12px;
}
.project-row small {
  display: block;
  color: var(--muted);
  margin-top: 2px;
}
.project-row .icon {
  width: 40px;
  color: var(--muted);
}
.danger {
  background: #b33427;
}
form, .confirm-trash {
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
