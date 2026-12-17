// 入网码（/api/net）管理端对接层：签发 / 吊销入网码，列出 / 强制关闭远程会话。
// 与 fmApi 同约定：返回解包后的响应体。公开的 /net/remote/* 由客户端调用，后台页不用。
import client from './client'

// opts: { note, expires_in_s, max_uses }，缺省项由后端按全局设置补。
export async function createToken(opts = {}) {
  const { data } = await client.post('/net/tokens', opts)
  return data
}
export async function listTokens() {
  const { data } = await client.get('/net/tokens')
  return data.items || []
}
export const revokeToken = async (id) => (await client.post('/net/tokens/revoke', { id })).data

// 远程会话：dawnnet remote 用入网码公布的地址，管理端只看列表并可强制关闭（地址不下发）。
export async function listRemotes() {
  const { data } = await client.get('/net/remotes')
  return data.items || []
}
export const closeRemote = async (id) => (await client.post('/net/remotes/close', { id })).data
