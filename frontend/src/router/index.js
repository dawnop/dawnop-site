import { createRouter, createWebHistory } from 'vue-router'
import { auth } from '../store/auth'
import { progressStart, progressDone } from '../progress'
import { setTitle } from '../utils/title'
import PublicLayout from '../components/PublicLayout.vue'
import AdminLayout from '../components/AdminLayout.vue'

// history 路由：URL 干净（/article/x，利于 SEO 与分享）。
// 代价：刷新/直达子路径需 nginx 把任意路径回退到 index.html（try_files 兜底）。
const routes = [
  {
    path: '/',
    component: PublicLayout,
    children: [
      { path: '', name: 'home', component: () => import('../views/HomeView.vue') },
      {
        path: 'article/:slug',
        name: 'article',
        component: () => import('../views/ArticleView.vue'),
      },
      {
        path: 'p/:slug',
        name: 'page',
        component: () => import('../views/PageView.vue'),
      },
      {
        path: 'tags',
        name: 'tags',
        meta: { title: '标签' },
        component: () => import('../views/TagsView.vue'),
      },
      {
        path: 'search',
        name: 'search',
        meta: { title: '搜索' },
        component: () => import('../views/SearchView.vue'),
      },
      {
        path: 'tag/:slug',
        name: 'tag',
        component: () => import('../views/TagView.vue'),
      },
    ],
  },

  // 公开上传链接页：匿名访客用，token 在 #片段里。独立页面，不套前台导航，也不需要登录
  {
    path: '/drop',
    name: 'drop',
    meta: { title: '上传文件' },
    component: () => import('../views/DropView.vue'),
  },

  // dawnnet 客户端公开下载页：纯静态，不需要登录
  {
    path: '/net',
    name: 'net',
    meta: { title: '远程控制客户端' },
    component: () => import('../views/NetView.vue'),
  },

  {
    path: '/chat',
    component: () => import('../views/chat/ChatLayout.vue'),
    children: [
      {
        path: '',
        name: 'chat',
        meta: { title: '聊天室' },
        component: () => import('../views/chat/ChatRoomListView.vue'),
      },
      {
        path: ':slug',
        name: 'chat-room',
        meta: { title: '聊天室' },
        component: () => import('../views/chat/ChatRoomView.vue'),
      },
    ],
  },

  {
    path: '/paste',
    component: () => import('../views/paste/PasteLayout.vue'),
    children: [
      {
        path: '',
        name: 'paste',
        meta: { title: '剪贴板' },
        component: () => import('../views/paste/PasteListView.vue'),
      },
      {
        path: 'new',
        name: 'paste-new',
        meta: { title: '新建剪贴板' },
        component: () => import('../views/paste/PasteNewView.vue'),
      },
      {
        path: ':id',
        name: 'paste-detail',
        meta: { title: '剪贴板' },
        component: () => import('../views/paste/PasteDetailView.vue'),
      },
    ],
  },

  // 未知路径独立显示 404，避免没有匹配路由时出现空白页面
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    meta: { title: '404 · 页面不存在' },
    component: () => import('../views/NotFoundView.vue'),
  },

  // 后台登录：独立，无侧边栏布局
  {
    path: '/admin/login',
    name: 'admin-login',
    component: () => import('../views/admin/LoginView.vue'),
  },

  // 后台：独立侧边栏布局，需登录
  {
    path: '/admin',
    component: AdminLayout,
    meta: { requiresAuth: true },
    children: [
      {
        path: 'pastes',
        name: 'admin-pastes',
        component: () => import('../views/admin/PastesAdminView.vue'),
      },
      {
        path: '',
        name: 'admin-home',
        component: () => import('../views/admin/DashboardView.vue'),
      },
      {
        path: 'articles',
        name: 'admin-articles',
        component: () => import('../views/admin/ArticlesAdminView.vue'),
      },
      {
        path: 'articles/new',
        name: 'admin-article-new',
        component: () => import('../views/admin/ArticleEditView.vue'),
      },
      {
        path: 'articles/:id/edit',
        name: 'admin-article-edit',
        component: () => import('../views/admin/ArticleEditView.vue'),
      },
      {
        path: 'tags',
        name: 'admin-tags',
        component: () => import('../views/admin/TagsAdminView.vue'),
      },
      {
        path: 'pages',
        name: 'admin-pages',
        component: () => import('../views/admin/PagesAdminView.vue'),
      },
      {
        path: 'pages/new',
        name: 'admin-page-new',
        component: () => import('../views/admin/PageEditView.vue'),
      },
      {
        path: 'pages/:id/edit',
        name: 'admin-page-edit',
        component: () => import('../views/admin/PageEditView.vue'),
      },
      {
        path: 'viz',
        name: 'admin-viz',
        component: () => import('../views/admin/VizAdminView.vue'),
      },
      {
        path: 'viz/new',
        name: 'admin-viz-new',
        component: () => import('../views/admin/VizEditView.vue'),
      },
      {
        path: 'viz/:id/edit',
        name: 'admin-viz-edit',
        component: () => import('../views/admin/VizEditView.vue'),
      },
      {
        path: 'files',
        name: 'admin-files',
        component: () => import('../views/admin/FilesLabView.vue'),
      },
      {
        path: 'drops',
        name: 'admin-drops',
        component: () => import('../views/admin/DropsAdminView.vue'),
      },
      {
        path: 'chat',
        name: 'admin-chat',
        component: () => import('../views/admin/ChatAdminView.vue'),
      },
      {
        path: 'net',
        name: 'admin-net',
        component: () => import('../views/admin/NetAdminView.vue'),
      },
      // 自建文件管理器试用期的旧地址，保留跳转
      { path: 'files-lab', redirect: { name: 'admin-files' } },
      {
        path: 'monitor',
        name: 'admin-monitor',
        component: () => import('../views/admin/MonitorView.vue'),
      },
      {
        path: 'settings',
        name: 'admin-settings',
        component: () => import('../views/admin/SettingsAdminView.vue'),
      },
    ],
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior() {
    return { top: 0 }
  },
})

router.beforeEach((to) => {
  progressStart()
  if (to.matched.some((r) => r.meta.requiresAuth) && !auth.isAuthenticated) {
    // 本次导航将被重定向中止（不会触发 afterEach），先平衡掉计数；
    // 重定向到登录页会再次触发 beforeEach 重新计数。
    progressDone()
    return { name: 'admin-login', query: { redirect: to.fullPath } }
  }
})

// afterEach 在导航完成（含被「未保存」守卫取消的失败导航）后都会触发，保证收尾。
// 顺带兜底页面标题：动态页（文章/内容页）会在数据加载后自设更具体的标题，此处先按
// meta.title 或站点名重置，避免从某页跳到无动态标题的页面时残留上一页的标题。
router.afterEach((to) => {
  progressDone()
  setTitle(to.meta?.title)
})
router.onError(() => progressDone())

export default router
