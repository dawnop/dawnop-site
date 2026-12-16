import client from './client'

// 文件管理接口对接层单独成文件（接口面大且自成一体），此处以命名空间统一从 api 出口导出，
// 使全站一律 `import { xxxApi } from '../api'`：用法 `import { fmApi } from '../api'` → `fmApi.listDir(...)`。
export * as fmApi from './fmApi'
export * as netApi from './netApi'

// ---- 鉴权 ----
export const authApi = {
  // 后端用 OAuth2 表单，需 application/x-www-form-urlencoded
  login(username, password) {
    const form = new URLSearchParams()
    form.append('username', username)
    form.append('password', password)
    return client.post('/auth/login', form)
  },
}

// ---- 文章 ----
export const articlesApi = {
  listPublished(page = 1, size = 10, tag = null) {
    const params = { page, size }
    if (tag) params.tag = tag
    return client.get('/articles', { params })
  },
  getBySlug(slug) {
    return client.get(`/articles/${slug}`)
  },
  listAll(page = 1, size = 20, filters = {}) {
    const params = { page, size }
    if (filters.published !== undefined && filters.published !== null)
      params.published = filters.published
    if (filters.page_id !== undefined && filters.page_id !== null) params.page_id = filters.page_id
    if (filters.q) params.q = filters.q
    return client.get('/articles/admin', { params })
  },
  getForEdit(id) {
    return client.get(`/articles/admin/${id}`)
  },
  stats() {
    return client.get('/articles/admin/stats')
  },
  create(data) {
    return client.post('/articles', data)
  },
  update(id, data) {
    return client.put(`/articles/${id}`, data)
  },
  remove(id) {
    return client.delete(`/articles/${id}`)
  },
  // 导出接口需鉴权，故用带 token 的请求取 blob，再触发下载
  exportMarkdown(id) {
    return client.get(`/articles/${id}/export`, { responseType: 'blob' })
  },
}

// 文件管理的接口封装在 api/fmApi.js（自建文件管理器专用，直接对接 /api/fm）。

// ---- 标签 ----
export const tagsApi = {
  // 公开：仅含已发布文章的标签（带文章数，降序）
  list() {
    return client.get('/tags')
  },
  // 公开：按 slug 取单个标签（count 为已发布文章数）
  get(slug) {
    return client.get(`/tags/${slug}`)
  },
  // 后台：全量标签（带文章数，草稿也计入），供管理页与编辑器补全
  listAll() {
    return client.get('/tags/admin')
  },
  rename(id, name) {
    return client.put(`/tags/${id}`, { name })
  },
  remove(id) {
    return client.delete(`/tags/${id}`)
  },
  merge(sourceId, targetId) {
    return client.post('/tags/merge', { source_id: sourceId, target_id: targetId })
  },
  // 删除所有零文章标签，返回 {deleted}
  cleanup() {
    return client.post('/tags/cleanup')
  },
}

// ---- 全站搜索 ----
export const searchApi = {
  query(q, page = 1, size = 10) {
    return client.get('/search', { params: { q, page, size } })
  },
}

// ---- 页面 ----
export const pagesApi = {
  nav() {
    return client.get('/pages/nav')
  },
  get(slug) {
    return client.get(`/pages/${slug}`)
  },
  listArticles(slug, page = 1, size = 10) {
    return client.get(`/pages/${slug}/articles`, { params: { page, size } })
  },
  listAll() {
    return client.get('/pages/admin')
  },
  // 编辑页取单行（builtin 也返回），省得拉全量再 find
  getForEdit(id) {
    return client.get(`/pages/admin/${id}`)
  },
  create(data) {
    return client.post('/pages', data)
  },
  update(id, data) {
    return client.put(`/pages/${id}`, data)
  },
  remove(id) {
    return client.delete(`/pages/${id}`)
  },
  reorder(ids) {
    return client.post('/pages/reorder', { ids })
  },
}

// ---- 动态可视化组件（后台可编辑的交互 viz）----
export const vizApi = {
  listAll() {
    return client.get('/viz')
  },
  // 编辑页取单行，省得拉全量再 find
  getForEdit(id) {
    return client.get(`/viz/admin/${id}`)
  },
  // 公开读没有对应方法：文章里的 viz island 由 viz/registry.js 用裸 fetch 取，
  // 为的是避开 axios 的全局错误 toast（拼错 id 不该弹全局错误），理由写在那儿。
  create(data) {
    return client.post('/viz', data)
  },
  update(id, data) {
    return client.put(`/viz/${id}`, data)
  },
  remove(id) {
    return client.delete(`/viz/${id}`)
  },
}

// ---- 监控总览（本机 / 腾讯云 / 七牛 / Vault）----
export const monitorApi = {
  overview(refresh = false) {
    return client.get('/monitor', { params: refresh ? { refresh: 1 } : {} })
  },
}

// ---- 后台全局配置 ----
export const settingsApi = {
  get() {
    return client.get('/settings')
  },
  update(payload) {
    return client.put('/settings', payload)
  },
}
