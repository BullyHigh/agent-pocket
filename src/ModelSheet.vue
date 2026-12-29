<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
import { Check, Search } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import { ApiError, type ModelChoice, type ModelOption } from './api'
const props = defineProps<{
  load: () => Promise<ModelOption[]>
  model?: string
  effort?: string
  override?: ModelChoice
}>()
const emit = defineEmits<{
  close: []
  denied: [error: ApiError]
  apply: [choice?: ModelChoice]
}>()
const options = ref<ModelOption[]>([])
const model = computed(() => props.override?.model || props.model)
const query = ref('')
const loading = ref(false)
const failed = ref(false)
const selected = computed(() => options.value.find((m) => m.id === model.value))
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
  <BottomSheet title="模型与推理强度" @close="emit('close')">
    <label
      ><Search /><input
        v-model="query"
        type="search"
        aria-label="搜索模型"
        placeholder="搜索模型"
    /></label>
    <section>
      <p v-if="loading" class="hint">正在获取模型…</p>
      <button v-else-if="failed" class="more" @click="load">
        获取失败，点此重试
      </button>
      <p v-else-if="!matches.length" class="hint">没有匹配的模型</p>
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
    </section>
    <div class="effort">
      <span>推理强度</span>
      <label
        ><select
          :value="selected && effortFor(selected)"
          aria-label="推理强度"
          :disabled="!selected?.efforts.length"
          @change="selected && select(selected, ($event.target as HTMLSelectElement).value)"
        >
          <option
            v-for="level in selected?.efforts"
            :key="level"
            :value="level"
          >
            {{ level }}
          </option>
        </select></label
      >
    </div>
    <div class="actions">
      <button @click="emit('apply')">沿用原配置</button>
      <small>下次普通发送时生效</small>
    </div>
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
.model-row,
.effort,
.actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 0 8px;
  min-height: 40px;
}
.model-row {
  text-align: left;
  overflow-wrap: anywhere;
  border-radius: 7px;
}
.model-row[aria-pressed='true'] {
  background: var(--selected);
  color: var(--accent);
  font-weight: 600;
}
.effort {
  border-top: 1px solid var(--line);
  padding-block: 6px;
}
.effort select {
  text-transform: capitalize;
  min-width: 90px;
}
.actions small {
  color: var(--muted);
}
.actions {
  padding-block: 5px 10px;
}
</style>
