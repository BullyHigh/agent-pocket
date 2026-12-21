<script setup lang="ts">
import { computed, ref } from 'vue'
import { Bot, Check, ChevronDown, Shield, ShieldAlert, ShieldCheck, SlidersHorizontal } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import { sandboxLabels, approvalLabels, type PermissionChoice } from './api'
import { presets, presetName } from './permissions'

const props = defineProps<{
  permission: string
  approval: string
  currentPreset?: string
  newChat: boolean
  summary: string
  choice: PermissionChoice
  available: boolean
  disabled: boolean
}>()
const emit = defineEmits<{
  close: []
  change: [choice: PermissionChoice]
}>()
const icons = { 只读: Shield, 请求审批: ShieldCheck, 代我审批: Bot, 完全访问: ShieldAlert }
const policies = ['manual', 'auto', 'never'] as const
const expanded = ref(false)
const staged = computed(() => !!(props.choice.sandbox || props.choice.approval))
const selected = computed(() => staged.value
  ? presetName(props.choice.sandbox, props.choice.approval)
  : props.currentPreset)

function confirmFullAccess(automatic: boolean) {
  const warning = automatic ? '无需再向你申请审批。' : ''
  return confirm('Codex 可修改工作区外的文件并访问网络。' + warning + '后续轮次也可能沿用。确认切换？')
}
function select(choice: PermissionChoice) {
  if (choice.sandbox === 'dangerFullAccess' && !confirmFullAccess(choice.approval === 'never')) return
  emit('change', { ...choice })
  expanded.value = false
}
function choose<K extends keyof PermissionChoice>(field: K, key: PermissionChoice[K]) {
  const value = props.choice[field] === key ? undefined : key
  if (value === 'dangerFullAccess' && !confirmFullAccess(props.choice.approval === 'never')) return
  emit('change', { ...props.choice, [field]: value })
}
</script>

<template>
  <BottomSheet title="权限模式" @close="emit('close')">
    <template #actions>
      <button v-if="staged" class="reset" @click="emit('change', {})">
        撤销更改
      </button>
    </template>
    <section>
      <p v-if="!available" role="status">服务端暂未启用权限切换。更新后重新点盾牌即可重试。</p>
      <p v-if="!currentPreset || staged" class="current">
        {{ summary }}
      </p>
      <button
        v-for="item in presets"
        :key="item.name"
        class="mode"
        :disabled="disabled || !available"
        :aria-pressed="selected === item.name"
        @click="select(item.choice)"
      >
        <component :is="icons[item.name]" :class="item.choice.sandbox" />
        <span>{{ item.name }}<small>{{ item.note }}</small></span>
        <small v-if="selected === item.name" class="badge">
          {{ staged ? '下次' : newChat ? '默认' : '当前' }}<Check />
        </small>
      </button>
      <button class="mode" :aria-expanded="expanded" @click="expanded = !expanded">
        <SlidersHorizontal /><span>自定义</span>
        <small v-if="staged && !selected" class="badge">下次<Check /></small>
        <ChevronDown class="chevron" />
      </button>
      <div v-if="expanded" class="custom">
        <h3>本机权限<span>{{ permission }}</span></h3>
        <div role="group" aria-label="本机权限">
          <button
            v-for="(label, key) in sandboxLabels"
            :key="key"
            :disabled="disabled || !available"
            :aria-pressed="choice.sandbox === key"
            @click="choose('sandbox', key)"
          >{{ label }}</button>
        </div>
        <h3>审批方式<span>{{ approval }}</span></h3>
        <div role="group" aria-label="审批方式">
          <button
            v-for="key in policies"
            :key="key"
            :disabled="disabled || !available"
            :aria-pressed="choice.approval === key"
            @click="choose('approval', key)"
          >{{ approvalLabels[key] }}</button>
        </div>
        <p>未选的设置沿用{{ newChat ? '默认值' : '会话' }}。再次点选可取消。</p>
      </div>
      <p>下次直接发送时生效，排队和插入不受影响。</p>
    </section>
  </BottomSheet>
</template>

<style scoped>
section {
  overflow: auto;
  padding: 0 3px 6px;
}
h3 {
  display: flex;
  justify-content: space-between;
  margin: 0;
  padding: 7px 2px;
  font-size: 13px;
}
h3 span, small, p {
  color: var(--muted);
  font-size: 12px;
  font-weight: 400;
}
.mode {
  display: flex;
  align-items: center;
  text-align: left;
  width: 100%;
  gap: 10px;
  padding: 9px;
  border-radius: 9px;
  min-height: 42px;
}
.mode span {
  flex: 1;
}
small {
  display: block;
}
.badge {
  display: flex;
  align-items: center;
  gap: 3px;
  color: var(--accent);
  white-space: nowrap;
}
.dangerFullAccess {
  color: #ac411e;
}
[aria-pressed='true'] {
  color: var(--accent);
  background: var(--selected);
}
[aria-expanded='true'] .chevron {
  transform: rotate(180deg);
}
.custom {
  padding: 0 8px;
  border-block: 1px solid var(--line);
}
[role='group'] {
  display: flex;
  gap: 4px;
}
[role='group'] button {
  flex: 1;
  font-size: 13px;
  border-radius: 7px;
  min-height: 36px;
  padding: 0 2px;
  background-color: #f5f6f8;
}
[role='group'] button[aria-pressed='true'] {
  background-color: var(--selected);
}
.reset {
  color: var(--accent);
  font-size: 13px;
  min-height: 36px;
}
p {
  margin: 7px 6px;
}
</style>
