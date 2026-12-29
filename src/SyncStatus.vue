<script setup lang="ts">
import { computed } from 'vue'
import { useRunClock } from './runClock'

const props = defineProps<{
  startedAt?: number | null
  syncedAt: number
  attention: boolean
  compacting: boolean
  replying: boolean
  online: boolean
}>()

// Keep the one-second updates local to the badge, even in a long thread.
const { now, delayed } = useRunClock(() => props.syncedAt)

const status = computed(() => {
  if (!props.online) return '同步失败'
  if (!props.syncedAt) return '正在同步…'
  if (delayed.value) return '同步延迟'
  if (props.compacting) return '正在压缩上下文'
  if (props.attention) return '等待你处理'
  return props.replying ? '正在回复' : '运行中'
})
const elapsed = computed(() => {
  if (!props.startedAt || !now.value) return ''
  const seconds = Math.max(0, Math.floor(now.value / 1000) - props.startedAt)
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  return (
    (hours ? hours + ' 小时 ' : '') +
    (hours || minutes ? minutes + ' 分 ' : '') +
    (seconds % 60) + ' 秒'
  )
})
</script>

<template>
  <span>{{ status }}{{ elapsed ? ' · ' + elapsed : '' }}</span>
</template>
