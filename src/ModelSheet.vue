<script setup lang="ts">
import { computed, ref, onMounted, watch } from 'vue'
import { Check, ChevronLeft, ChevronRight, Search } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import { ApiError, type ModelChoice, type ModelOption } from './api'
const props = defineProps<{
  choosingModel: boolean
  load: () => Promise<ModelOption[]>
  model?: string
  effort?: string
  override?: ModelChoice
}>()
const emit = defineEmits<{
  models: []
  back: []
  close: []
  denied: [error: ApiError]
  apply: [choice: ModelChoice]
}>()
const options = ref<ModelOption[]>([])
const model = computed(() => props.override?.model || props.model)
const query = ref('')
const loading = ref(false)
const failed = ref(false)
const selected = computed(() => options.value.find((m) => m.id === model.value))
const effort = computed(() => selected.value && effortFor(selected.value))
const navigation = ref<HTMLButtonElement>()
watch(() => props.choosingModel, () => {
  query.value = ''
  navigation.value?.focus()
}, { flush: 'post' })
const matches = computed(() =>
  options.value.filter((m) =>
    (m.name + ' ' + m.id)
      .toLowerCase()
      .includes(query.value.toLowerCase().trim()),
  ),
)
function effortFor(m: ModelOption) {
  const current = props.override?.effort || props.effort
  if (current && m.efforts.includes(current)) return current
  return m.efforts.includes(m.defaultEffort) ? m.defaultEffort : m.efforts[0]
}
function select(m: ModelOption, effort = effortFor(m)) {
  emit('apply', { model: m.id, effort })
}
async function load() {
  loading.value = true
  failed.value = false
  try {
    options.value = await props.load()
  } catch (e) {
    if (e instanceof ApiError && [401, 403].includes(e.code)) emit('denied', e)
    failed.value = true
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>
<template>
  <BottomSheet :title="choosingModel ? '切换模型' : '推理强度'" @close="emit('close')">
    <template v-if="choosingModel" #leading>
      <button ref="navigation" class="icon" aria-label="返回推理强度" @click="emit('back')">
        <ChevronLeft />
      </button>
    </template>
    <label v-if="choosingModel">
      <Search />
      <input
        v-model="query"
        type="search"
        aria-label="搜索模型"
        placeholder="搜索模型"
      />
    </label>
    <section :key="choosingModel ? 'models' : 'efforts'">
      <p v-if="loading" class="hint">正在获取模型…</p>
      <button v-else-if="failed" class="more" @click="load">
        获取失败，点此重试
      </button>
      <template v-else-if="choosingModel">
        <p v-if="!matches.length" class="hint">没有匹配的模型</p>
        <button
          v-for="m in matches"
          :key="m.id"
          class="model-row"
          :aria-pressed="model === m.id"
          :disabled="!m.efforts.length"
          @click="select(m)"
        >
          {{ m.name }} <Check v-if="model === m.id" />
        </button>
      </template>
      <template v-else-if="selected?.efforts.length">
        <button
          v-for="level in selected.efforts"
          :key="level"
          class="effort-row"
          :aria-pressed="effort === level"
          @click="select(selected, level)"
        >
          {{ level }} <Check v-if="effort === level" />
        </button>
      </template>
      <p v-else class="hint">请先选择支持推理强度的模型</p>
    </section>
    <button v-if="!choosingModel" ref="navigation" class="switch-model" @click="emit('models')">
      切换模型 <span>{{ selected?.name || model }}</span><ChevronRight />
    </button>
  </BottomSheet>
</template>
<style scoped>
label {
  flex: none;
}
section {
  overflow-y: auto;
  overscroll-behavior: contain;
  max-height: 45dvh;
  padding-block: 5px;
}
section button[aria-pressed],
.switch-model {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 0 8px;
  min-height: 44px;
}
section button[aria-pressed] {
  text-align: left;
  overflow-wrap: anywhere;
  border-radius: 7px;
}
section button[aria-pressed='true'] {
  background: var(--selected);
  color: var(--accent);
  font-weight: 600;
}
.effort-row {
  text-transform: capitalize;
}
.switch-model {
  flex: none;
  border-top: 1px solid var(--line);
  white-space: nowrap;
}
.switch-model span {
  color: var(--muted);
  margin-left: auto;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
