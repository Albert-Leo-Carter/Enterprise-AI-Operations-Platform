import type { Directive } from 'vue'
import { useAuthStore } from '@/stores/auth'

/**
 * Button-level RBAC directive: v-permission="'datasource:manage'"
 */
export const permissionDirective: Directive<HTMLElement, string> = {
  mounted(el, binding) {
    const auth = useAuthStore()
    if (binding.value && !auth.hasPermission(binding.value)) {
      el.style.display = 'none'
    }
  },
  updated(el, binding) {
    const auth = useAuthStore()
    if (binding.value && !auth.hasPermission(binding.value)) {
      el.style.display = 'none'
    } else {
      el.style.display = ''
    }
  },
}
