<template>
  <section
    class="glass-card"
    :class="[`variant-${variant}`, { 'is-hoverable': hoverable, 'no-pad': noPadding }]"
  >
    <div class="glass-card-top-sheen" />
    <slot />
  </section>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    variant?: 'default' | 'ai' | 'highlight'
    hoverable?: boolean
    noPadding?: boolean
  }>(),
  {
    variant: 'default',
    hoverable: false,
    noPadding: false,
  }
)
</script>

<style scoped>
.glass-card {
  position: relative;
  background: var(--eaop-bg-glass);
  backdrop-filter: var(--eaop-blur-glass);
  -webkit-backdrop-filter: var(--eaop-blur-glass);
  border: 1px solid var(--eaop-border-subtle);
  border-radius: var(--eaop-radius-md);
  padding: var(--eaop-space-5);
  box-shadow: var(--eaop-shadow-card);
  transition: transform var(--eaop-duration-base) var(--eaop-ease-standard),
    border-color var(--eaop-duration-base) var(--eaop-ease-standard),
    box-shadow var(--eaop-duration-base) var(--eaop-ease-standard),
    background-color var(--eaop-duration-base) var(--eaop-ease-standard);
  overflow: hidden;
}

.glass-card.no-pad {
  padding: 0;
}

.glass-card-top-sheen {
  position: absolute;
  top: 0;
  left: 12%;
  right: 12%;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(56, 189, 248, 0.42), transparent);
  pointer-events: none;
}

.glass-card.variant-ai {
  border-color: var(--eaop-border-ai);
}

.glass-card.variant-ai .glass-card-top-sheen {
  background: linear-gradient(90deg, transparent, rgba(139, 92, 246, 0.56), transparent);
}

.glass-card.variant-highlight {
  border-color: var(--eaop-border-glow);
}

.glass-card.is-hoverable:hover {
  transform: translateY(-2px);
  background: var(--eaop-bg-glass-hover);
  border-color: var(--eaop-border-glow);
  box-shadow: var(--eaop-shadow-hover);
}

.glass-card.variant-ai.is-hoverable:hover {
  border-color: var(--eaop-border-ai);
  box-shadow: var(--eaop-shadow-ai);
}
</style>
