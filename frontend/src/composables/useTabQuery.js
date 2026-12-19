// 标签页状态放进 ?tab=，刷新与分享链接都能回到原标签。第一个标签是默认值，不写进地址。
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

export function useTabQuery(names) {
  const route = useRoute()
  const router = useRouter()
  return computed({
    get: () => (names.includes(route.query.tab) ? route.query.tab : names[0]),
    set: (v) => {
      const query = { ...route.query }
      if (v === names[0]) delete query.tab
      else query.tab = v
      router.replace({ query })
    },
  })
}
