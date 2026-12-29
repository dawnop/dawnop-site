// 聊天室接口。公开端用独立 axios 实例：不带后台凭据，也不触发登录跳转；
// 管理端复用带 token 的统一实例（client.js）。
import axios from 'axios'
import client from './client'

const pub = axios.create({ baseURL: '/api/chat', timeout: 20000 })
const enc = encodeURIComponent

// 公开端凭据只走请求头：成员密钥 X-Chat-Key，密码房令牌 X-Room-Token。
function headers(key, token) {
  const h = {}
  if (key) h['X-Chat-Key'] = key
  if (token) h['X-Room-Token'] = token
  return h
}

export const listRooms = async () => (await pub.get('/rooms')).data
export const getRoom = async (slug, { token } = {}) =>
  (await pub.get(`/rooms/${enc(slug)}`, { headers: headers('', token) })).data

// 三种读法：不带 after/before = 最近 limit 条；before=<id> = 更早；after=<seq>&wait=<秒> = 增量（长轮询）。
// 长轮询最多挂 25 秒，超时给到 35 秒；signal 用来在离开房间时取消在途请求。
export const getMessages = async (slug, params, { token, signal } = {}) =>
  (
    await pub.get(`/rooms/${enc(slug)}/messages`, {
      params,
      headers: headers('', token),
      timeout: 35000,
      signal,
    })
  ).data

export const postMessage = async (slug, body, { key, token } = {}) =>
  (await pub.post(`/rooms/${enc(slug)}/messages`, body, { headers: headers(key, token) })).data

// ---- 附件（设计稿 4.2 / 4.4 / 5.5）----
// 申请上传位：{name,size,kind_hint} -> 201 {attachment_id,key,token,expires_at}
export const requestAttachment = async (slug, body, { key, token, signal } = {}) =>
  (
    await pub.post(`/rooms/${enc(slug)}/attachments`, body, {
      headers: headers(key, token),
      signal,
    })
  ).data
// 七牛直传完成后确认：200 回公开形状的附件对象
export const completeAttachment = async (slug, id, { key, token, signal } = {}) =>
  (
    await pub.post(`/rooms/${enc(slug)}/attachments/${id}/complete`, null, {
      headers: headers(key, token),
      signal,
    })
  ).data
// 批量换签（最多 100 个 id）：回 [{...附件}] 或 {items:[...]}，失效的是 {id, removed:true}
export async function signAttachments(slug, ids, { token } = {}) {
  const r = (
    await pub.post(`/rooms/${enc(slug)}/attachments/sign`, { ids }, { headers: headers('', token) })
  ).data
  return Array.isArray(r) ? r : r?.items || r?.attachments || []
}

// 入房：成功回 {room_token, expires_at}；403 密码错或房间不存在，429/503 带 Retry-After。
export const joinRoom = async (slug, password) =>
  (await pub.post(`/rooms/${enc(slug)}/join`, { password })).data

// 只凭密码入房：成功回 {slug, name, room_token, expires_at}；错误与 joinRoom 完全一致。
export const joinByPassword = async (password) => (await pub.post('/join', { password })).data

export function errorText(error) {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  // 422 字段错误形状：[{msg}]
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg)
  return error?.response ? '请求失败，请稍后重试' : '网络异常，请检查连接'
}
export const errorStatus = (error) => error?.response?.status || 0
export function retryAfterMs(error) {
  const v = Number(error?.response?.headers?.['retry-after'])
  return Number.isFinite(v) && v > 0 ? v * 1000 : 0
}

// ---- 管理端（需登录）----
export const chatAdmin = {
  rooms: async () => (await client.get('/chat/admin/rooms')).data,
  createRoom: async (body) => (await client.post('/chat/admin/rooms', body)).data,
  updateRoom: async (id, body) => (await client.put(`/chat/admin/rooms/${id}`, body)).data,
  lockRoom: async (id, locked) =>
    (await client.post(`/chat/admin/rooms/${id}/${locked ? 'lock' : 'unlock'}`)).data,
  purgeRoom: async (id, body = {}) =>
    (await client.post(`/chat/admin/rooms/${id}/purge`, body)).data,
  setPassword: async (id, password) =>
    (await client.post(`/chat/admin/rooms/${id}/password`, { password })).data,
  evictRoom: async (id) => (await client.post(`/chat/admin/rooms/${id}/evict`)).data,
  deleteRoom: async (id) => (await client.post(`/chat/admin/rooms/${id}/delete`)).data,
  say: async (id, body) => (await client.post(`/chat/admin/rooms/${id}/messages`, { body })).data,
  messages: async (params) => (await client.get('/chat/admin/messages', { params })).data,
  deleteMessages: async (ids) => (await client.post('/chat/admin/messages/delete', { ids })).data,
  recallMessages: async (ids) => (await client.post('/chat/admin/messages/recall', { ids })).data,
  bans: async () => (await client.get('/chat/admin/bans')).data,
  ban: async (body) => (await client.post('/chat/admin/bans', body)).data,
  unban: async (ids) => (await client.post('/chat/admin/bans/delete', { ids })).data,
  settings: async () => (await client.get('/chat/admin/settings')).data,
  saveSettings: async (body) => (await client.put('/chat/admin/settings', body)).data,
  stats: async () => (await client.get('/chat/admin/stats')).data,
  destroyAttachments: async (ids, block = false, reason = '') =>
    (await client.post('/chat/admin/attachments/destroy', { ids, block, reason })).data,
}
