<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
import { ChevronRight, RefreshCw, Search, Shield } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import { ApiError, type ResetOutcome, type UsageReport, type Client } from './api'

const props = defineProps<{
  load: (force?: boolean) => Promise<UsageReport>
  cached?: UsageReport
  resetQuota?: Client['resetQuota']
  history: boolean
  permission: string
  font: number
  expand: boolean
}>()
const emit = defineEmits<{
  close: []
  records: []
  denied: [error: ApiError]
  'update:font': [value: number]
  'update:expand': [value: boolean]
}>()
const report = ref(props.cached)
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
  <BottomSheet title="设置" @close="emit('close')">
    <section class="settings">
      <div class="line">
        <strong>Codex 额度</strong>
        <button
          class="icon"
          aria-label="刷新额度"
          :disabled="loading || resetting"
          @click="refresh(true)"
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
      <div class="line setting">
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
      <button
        v-if="history"
        class="line setting"
        aria-label="会话记录"
        @click="emit('records')"
      >
        <span><Search /> 搜索本次会话记录</span><ChevronRight />
      </button>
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
