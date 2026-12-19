import admin from './admin.js'
import files from './files.js'
import drop from './drop.js'
import net from './net.js'
import paste from './paste.js'
import chat from './chat.js'

export { admin, files, drop, net, paste, chat }
// 按 API 来源归并，供键覆盖对账。
export const bySource = { admin: [admin, files, drop, net], paste: [paste], chat: [chat] }
