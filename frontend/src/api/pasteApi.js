// 匿名实例不继承后台凭据，也不触发后台登录跳转。
import axios from 'axios'
const client = axios.create({ baseURL: '/api/pastes', timeout: 20000 })
const enc = encodeURIComponent
export const listPastes = async (params) => (await client.get('', { params })).data
// confirm：阅后即焚帖只有带 confirm 才会取走正文并销毁；token：创建者的删除令牌（读取不销毁）。
export const getPaste = async (id, { confirm = false, token = '' } = {}) =>
  (
    await client.get(`/${enc(id)}`, {
      params: confirm ? { confirm: 1 } : undefined,
      headers: token ? { 'X-Paste-Delete-Token': token } : undefined,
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
