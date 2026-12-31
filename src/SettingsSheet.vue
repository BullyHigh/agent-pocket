<script setup lang="ts">
import { computed, ref, onMounted, watch } from 'vue'
import { ChevronRight, Clock3, RefreshCw, Shield } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import { ApiError, type ResetOutcome, type UsageReport, type Client, type ContextUsage, type Thread } from './api'

const props = defineProps<{
  thread?: Thread
  context: Client['context']
  compact?: Client['compact']
  canCompact: boolean
  canCancelCompact: boolean
  cancelNotice: string
  compacting: boolean
  compactStatus?: Thread['compact'] | 'sending'
  load: (force?: boolean) => Promise<UsageReport>
  cached?: UsageReport
  resetQuota?: Client['resetQuota']
  permission: string
  canSetPermissions?: boolean
  font: number
  expand: boolean
}>()
const emit = defineEmits<{
  close: []
  permissions: []
  cancelCompact: []
  denied: [error: ApiError]
  'update:font': [value: number]
  'update:expand': [value: boolean]
}>()
const report = ref(props.cached)
const contextUsage = ref<ContextUsage | null>()
const compactNotice = ref('')
const compactMessages = {
  queued: '',
  running: '正在压缩上下文…',
  completed: '上下文已压缩',
  failed: '压缩未完成',
  unknown: '压缩结果待确认，请稍后刷新',
}
const statusMessage = computed(() =>
  props.compactStatus === 'queued' && props.cancelNotice ? props.cancelNotice :
  props.compactStatus === 'sending' ? '' :
    props.compactStatus ? compactMessages[props.compactStatus] : compactNotice.value,
)
const contextFailed = ref(false)
const space = computed(() => {
  const usage = contextUsage.value
  if (!usage || !(usage.limit > 0)) return
  const remaining = Math.max(0, usage.limit - usage.used)
  const usedPercent = Math.min(100, 100 * usage.used / usage.limit)
  return { remaining, limit: usage.limit, usedPercent }
})
function tokens(n: number) {
  return n < 1000 ? String(n) : (n / 1000).toFixed(1).replace(/\.0$/, '') + 'K'
}
let contextVersion = 0
async function readContext() {
  const version = ++contextVersion
  const thread = props.thread
  if (!thread?.latest || props.compacting) return
  contextFailed.value = false
  try {
    const result = await props.context(thread.id)
    if (version === contextVersion) contextUsage.value = result
  } catch (e) {
    if (version !== contextVersion) return
    contextUsage.value = null
    contextFailed.value = true
    if (e instanceof ApiError && [401, 403].includes(e.code)) emit('denied', e)
  }
}
watch([() => props.thread?.latest, () => props.thread?.state, () => props.compacting, () => props.thread?.compact],
  () => void readContext(), { immediate: true })
async function runCompact() {
  if (!props.compact || !props.canCompact || !props.thread?.latest) return
  compactNotice.value = ''
  try {
    const { status } = await props.compact(props.thread.id, props.thread.latest)
    if (status !== 'queued' && status !== 'running') compactNotice.value = compactMessages[status]
  } catch (e) {
    if (e instanceof ApiError && [401, 403].includes(e.code)) emit('denied', e)
    compactNotice.value = e instanceof ApiError && e.code === 409
      ? e.message : '未能确认压缩结果，请稍后刷新'
  }
}
const windows = computed(() =>
  (report.value?.windows ?? []).map((w) => ({
    ...w,
    remaining: Math.max(0, Math.min(100, Math.round(100 - w.used))),
  })),
)
const lastReset = computed(() => windows.value.at(-1)?.resets)
const credits = computed(() => report.value?.resetCredits)
const resetting = ref(false)
const notice = ref('')
const outcomes: Record<ResetOutcome, string> = {
  reset: '已使用 1 张重置卡，Codex 额度已重置。',
  nothingToReset: '当前额度无需重置。',
  noCredit: '当前没有可用的重置卡。',
  alreadyRedeemed: '这张重置卡已使用。',
}
const expanded = ref(false)
const loading = ref(false)
const failed = ref(false)
function label(minutes?: number) {
  if (!minutes) return '额度'
  if (minutes === 10080) return '每周'
  if (minutes % 1440 === 0) return minutes / 1440 + ' 天'
  if (minutes % 60 === 0) return minutes / 60 + ' 小时'
  return minutes + ' 分钟'
}
function reset(time: number) {
  return new Date(time * 1000).toLocaleString('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}
async function resetQuota() {
  if (!props.resetQuota || resetting.value || !credits.value?.count) return
  if (
    !confirm('确认使用 1 张重置卡重置当前账号的 Codex 额度？使用后无法撤销。')
  ) return
  resetting.value = true
  notice.value = ''
  try {
    const { outcome } = await props.resetQuota()
    report.value = undefined
    await refresh(true)
    notice.value = outcomes[outcome]
  } catch (e) {
    if (e instanceof ApiError && [401, 403].includes(e.code)) emit('denied', e)
    report.value = undefined
    notice.value = '重置结果未确认，请先刷新额度核对，避免重复用卡。'
  } finally {
    resetting.value = false
  }
}
async function refresh(force = false) {
  notice.value = ''
  loading.value = true
  failed.value = false
  try {
    expanded.value = false
    report.value = await props.load(force)
  } catch (e) {
    failed.value = true
    if (e instanceof ApiError && [401, 403].includes(e.code)) emit('denied', e)
  } finally {
    loading.value = false
  }
}
onMounted(() => refresh())
</script>
<template>
  <BottomSheet title="配置" return-label="返回对话" @close="emit('close')">
    <section class="settings">
      <div class="line">
        <strong>Codex 额度</strong>
        <button
          class="icon"
          aria-label="刷新额度和上下文"
          :disabled="loading || resetting"
          @click="refresh(true); readContext()"
        >
          <RefreshCw />
        </button>
      </div>
      <p v-if="loading && !report">正在读取额度…</p>
      <p v-if="failed">{{ report ? '更新失败，显示上次额度' : '读取额度失败，请稍后刷新' }}</p>
      <p v-if="report && !windows.length">当前账号未提供额度数据</p>
      <div v-else v-for="(w, i) in windows" :key="i" class="usage">
        <div class="line">
          <span
            >{{ w.name === 'Codex' ? '' : w.name + ' · '
            }}{{ label(w.minutes) }}</span
          >
          <strong>剩余 {{ w.remaining }}%</strong>
        </div>
        <progress :value="w.remaining" max="100" aria-label="剩余额度" />
        <small v-if="i < windows.length - 1 && w.resets">
          {{ reset(w.resets) }} 重置
        </small>
      </div>
      <div v-if="lastReset || credits?.count" class="line reset-row">
        <small v-if="lastReset">{{ reset(lastReset) }} 重置</small>
        <button
          v-if="credits && credits.count > 0"
          class="credits"
          :aria-expanded="expanded"
          :disabled="resetting || loading || failed"
          @click="expanded = !expanded"
        >
          重置卡 {{ credits.count }} 张
        </button>
      </div>
      <div v-if="credits && expanded" class="details">
        <div v-for="(expiry, i) in credits.expirations" :key="i" class="line">
          <span>额度重置卡{{ credits.count > 1 ? ' ' + (i + 1) : '' }}</span>
          {{ expiry === null ? '无到期时间' : reset(expiry) + ' 到期' }}
        </div>
        <div v-if="credits.count > credits.expirations.length">
          {{ credits.count - credits.expirations.length }} 张卡暂未提供有效期
        </div>
        <button
          v-if="props.resetQuota"
          class="primary redeem"
          :disabled="resetting || loading || failed"
          @click="resetQuota"
        >
          {{ resetting ? '正在重置…' : '手动重置' }}
        </button>
      </div>
      <p v-if="notice" role="status">{{ notice }}</p>
      <div v-if="thread?.latest" class="context">
        <div class="line">
          <strong>当前上下文</strong>
          <strong v-if="space" class="context-usage">
            <svg
              viewBox="0 0 20 20"
              fill="none"
              role="meter"
              aria-label="上下文已用比例"
              aria-valuemin="0"
              aria-valuemax="100"
              :aria-valuenow="space.usedPercent"
            >
              <circle cx="10" cy="10" r="8" stroke="var(--line)" />
              <circle
                cx="10" cy="10" r="8" stroke="currentColor"
                pathLength="100"
                :stroke-dasharray="`${space.usedPercent} 100`"
                transform="rotate(-90 10 10)"
              />
            </svg>
            已用 {{ Math.floor(space.usedPercent) }}%
          </strong>
        </div>
        <div class="line">
          <small v-if="space">剩余 {{ tokens(space.remaining) }} / {{ tokens(space.limit) }} tokens</small>
          <small v-else>{{ contextFailed ? '读取失败，请刷新' : contextUsage === undefined ? '读取中…' : '暂无用量记录' }}</small>
          <button
            v-if="compactStatus === 'queued'"
            class="credits compact"
            :disabled="!canCancelCompact"
            @click="emit('cancelCompact')"
          >取消排队压缩</button>
          <button
            v-else-if="compact"
            class="credits compact"
            :disabled="!canCompact"
            aria-label="压缩上下文 /compact"
            @click="runCompact()"
          >
            <Clock3 v-if="compactStatus === 'sending'" :size="13" aria-label="等待送达" />
            {{ compactStatus === 'sending' && thread.turn ? '正在排队…' :
              compacting ? '压缩中…' : thread.turn ? '排队压缩 /compact' : '压缩 /compact' }}
          </button>
        </div>
        <small v-if="statusMessage" role="status">{{ statusMessage }}</small>
      </div>
      <button v-if="canSetPermissions" class="line setting" @click="emit('permissions')">
        <span><Shield /> 权限模式</span><span>{{ permission }}<ChevronRight /></span>
      </button>
      <div v-else class="line setting">
        <span><Shield /> 本机权限</span><span>{{ permission }}</span>
      </div>
      <div class="line setting">
        消息字号
        <div class="sizes">
          <button
            v-for="(size, i) in [13, 14, 16, 18]"
            :key="size"
            :aria-pressed="size === font"
            @click="emit('update:font', size)"
          >
            {{ ['小', '标准', '大', '特大'][i] }}
          </button>
        </div>
      </div>
      <label class="line setting"
        >默认折叠工具调用<input
          type="checkbox"
          :checked="!expand"
          @change="emit('update:expand', !expand)"
      /></label>
    </section>
  </BottomSheet>
</template>
<style scoped>
.settings {
  overflow: auto;
  padding: 0 4px 8px;
}
.line,
.line span {
  display: flex;
  align-items: center;
  gap: 5px;
}
.line {
  justify-content: space-between;
}
.reset-row {
  padding-bottom: 8px;
}
.credits {
  position: relative;
  margin-left: auto;
  padding: 2px 8px;
  border-radius: 999px;
  color: var(--accent);
  background: var(--selected);
  font-size: 11px;
  line-height: 16px;
}
.credits::before {
  content: '';
  position: absolute;
  inset: -6px 0;
}
.redeem {
  margin: 6px 0 0 auto;
}
.details {
  margin: 4px 0 8px;
  padding: 7px 10px;
  background: #f4f7fb;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--muted);
}
.usage {
  padding: 4px 0 0;
}
.usage + .usage {
  margin-top: 10px;
}
.context {
  border-top: 1px solid var(--line);
  padding: 9px 0;
}
.context .line:last-of-type {
  margin-top: 5px;
}
.compact {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  padding: 4px 10px;
  flex-shrink: 0;
}
.context-usage {
  display: flex;
  align-items: center;
  gap: 5px;
}
.context-usage svg {
  stroke-width: 3;
}
.context-usage,
.usage strong {
  color: var(--accent);
}
small,
p {
  color: var(--muted);
}
progress {
  display: block;
  width: 100%;
  height: 6px;
  margin: 5px 0;
  appearance: none;
}
progress::-webkit-progress-bar {
  background: #e9eef5;
  border-radius: 5px;
}
progress::-webkit-progress-value {
  background: var(--accent);
  border-radius: 5px;
}
.setting {
  background: none;
  padding: 0;
  width: 100%;
  min-height: 43px;
  border: 0;
  border-top: 1px solid var(--line);
  border-radius: 0;
}
.setting input {
  width: 18px;
  height: 18px;
  flex: none;
}
.sizes {
  display: flex;
  gap: 1px;
}
.sizes button {
  padding: 5px 8px;
  border-radius: 5px;
  font-size: 13px;
}
.sizes [aria-pressed='true'] {
  color: var(--accent);
  background: var(--selected);
}
</style>
