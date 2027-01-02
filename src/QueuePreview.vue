<script setup lang="ts">
import { computed } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import type { Thread } from './api'

const props = defineProps<{ queue: Thread['queue'] }>()
const first = computed(() => props.queue?.items?.[0])
</script>

<template>
  <button v-if="first" class="queued" aria-label="查看排队消息">
    已排队 {{ queue?.count }} 条
    <span>{{ first.text || first.files.join('、') }}</span>
    <ChevronDown />
  </button>
</template>
