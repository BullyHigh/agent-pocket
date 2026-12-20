<template>
  <h1 class="pocket-brand">
    <svg viewBox="0 0 48 56" aria-hidden="true" fill="currentColor">
      <circle cx="24" cy="4.5" r="3.2" />
      <path d="M22.5 6h3v6h-3z" />
      <rect x="6" y="10" width="36" height="24" rx="10" />
      <rect x="10" y="14" width="28" height="19" rx="6" fill="white" />
      <rect x="16.5" y="18.5" width="3.5" height="6" rx="1.75" />
      <rect x="28" y="18.5" width="3.5" height="6" rx="1.75" />
      <path
        d="M7 28h34q5 0 5 5v8q0 4-4 6l-15 7q-3 1.5-6 0L6 47q-4-2-4-6v-8q0-5 5-5Z"
        stroke="white"
      />
      <path
        d="m14 34.5 6 4.5-6 4.5m11 0h8"
        fill="none" stroke="white" stroke-linecap="round" stroke-linejoin="round"
        style="stroke-width: 3.2"
      />
    </svg>
    <span>Agent <b>Pocket</b></span>
  </h1>
</template>
<style scoped>
.pocket-brand {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  font-size: clamp(25px, 7.4vw, 34px);
  letter-spacing: -0.04em;
  font-weight: 680;
  margin: auto 0 clamp(20px, 4dvh, 38px);
}
.pocket-brand svg {
  width: 1.42em;
  height: auto;
  margin-bottom: 4px;
}
.pocket-brand svg,
.pocket-brand b {
  color: var(--accent);
  font-weight: inherit;
}
@media (max-height: 480px) {
  .pocket-brand {
    font-size: 22px;
    margin-bottom: 12px;
  }
}
@media (max-height: 320px) {
  .pocket-brand {
    display: none;
  }
}
</style>
