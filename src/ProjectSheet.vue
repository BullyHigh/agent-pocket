<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { Check, Folder, FolderPlus } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import { ApiError, type Client } from './api'

const props = defineProps<{
  projects: string[]
  chosen: string
  create?: Client['createProject']
}>()
const emit = defineEmits<{
  close: []
  select: [string]
  created: [string]
  denied: [ApiError]
}>()
const adding = ref(false)
const name = ref('')
const field = ref<HTMLInputElement>()
const saving = ref(false)
const error = ref('')
function add() {
  adding.value = true
  nextTick(() => field.value?.focus())
}
async function submit() {
  if (!props.create || saving.value || !name.value.trim()) return
  saving.value = true
  error.value = ''
  try {
    const result = await props.create(name.value.trim())
    emit('created', result.name)
  } catch (e) {
    if (e instanceof ApiError && e.code === 403) return emit('denied', e)
    error.value = e instanceof ApiError ? e.message : '创建结果未确认，请刷新项目列表。'
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <BottomSheet :title="adding ? '新建项目' : '选择工作目录'" @close="emit('close')">
    <form v-if="adding" @submit.prevent="submit">
      <label>
        <Folder />
        <input
          ref="field" type="text" v-model="name" maxlength="80"
          aria-label="项目名称" placeholder="项目名称" autocomplete="off"
          :readonly="saving" @input="error = ''"
        />
      </label>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-else>在电脑的 ~/projects/ 下创建新目录，并添加到 Codex。</p>
      <div class="actions">
        <button type="button" @click="adding = false" :disabled="saving">返回</button>
        <button class="primary" :disabled="saving || !name.trim()">
          {{ saving ? '正在创建…' : '创建并选中' }}
        </button>
      </div>
    </form>
    <section class="directory-options" v-else>
      <button v-if="create" class="add" @click="add"><FolderPlus />新建项目</button>
      <button
        v-for="p in projects" :key="p" :aria-current="p === chosen"
        @click="emit('select', p)"
      >
        <Folder /><span>{{ p }}</span><Check v-if="p === chosen" />
      </button>
    </section>
  </BottomSheet>
</template>
<style scoped>
.add {
  color: var(--accent);
  margin-bottom: 4px;
  border-bottom: 1px solid var(--line);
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
