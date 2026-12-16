// 匿名实例不继承后台凭据，也不触发后台登录跳转。
import axios from 'axios'
const client = axios.create({ baseURL: '/api/pastes', timeout: 20000 })
const enc = encodeURIComponent
export const listPastes = async (params) => (await client.get('', { params })).data
// 读取凭据：token 是创建者的删除令牌，unlock 是解锁令牌（只走请求头，不进 URL）。
function readHeaders(token, unlock) {
  const headers = {}
  if (token) headers['X-Paste-Delete-Token'] = token
  if (unlock) headers['X-Paste-Unlock'] = unlock
  return headers
}
// confirm：阅后即焚帖只有带 confirm 才会取走正文并销毁。
// 带密码的帖未解锁时返回 { locked_by_password: true }，不含正文。
export const getPaste = async (id, { confirm = false, token = '', unlock = '' } = {}) =>
  (
    await client.get(`/${enc(id)}`, {
      params: confirm ? { confirm: 1 } : undefined,
      headers: readHeaders(token, unlock),
    })
  ).data
// 用密码换一枚短期解锁令牌：{ unlock_token, expires_at }。解锁本身不会销毁阅后即焚帖。
export const unlockPaste = async (id, password) =>
  (await client.post(`/${enc(id)}/unlock`, { password })).data
// raw 视图的请求头无法由链接携带，带密码的帖要先取回文本再打开。
export const fetchRaw = async (id, { token = '', unlock = '' } = {}) =>
  (
    await client.get(`/${enc(id)}/raw`, {
      headers: readHeaders(token, unlock),
      responseType: 'text',
      transformResponse: (d) => d,
    })
  ).data
export const createPaste = async (body) => (await client.post('', body)).data
export const deletePaste = async (id, token) =>
  (await client.post(`/${enc(id)}/delete`, {}, { headers: { 'X-Paste-Delete-Token': token } })).data
export const rawUrl = (id) => `/api/pastes/${enc(id)}/raw`
export const getConfig = async () => (await client.get('/config')).data
export function errorText(error) {
  const detail = error?.response?.data?.detail
  return typeof detail === 'string' ? detail : '请求失败，请稍后重试'
}
