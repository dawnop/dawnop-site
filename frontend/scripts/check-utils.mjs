// 前端纯工具函数的快速单元测试（零 DOM / 零浏览器依赖，node --test 执行）。
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  DAWNNET_PLATFORMS,
  DAWNNET_VERSION,
  dawnnetFile,
  dawnnetUrl,
  isAvailable,
  parseSums,
  sumsUrl,
} from '../src/utils/dawnnet.js'
import {
  displayName,
  isImageFile,
  normalizePastedText,
  shouldAttachPastedText,
  stripJpegBytes,
  uploadMime,
} from '../src/utils/chatAttach.js'
import { parseFrontmatter } from '../src/utils/frontmatter.js'
import { firstH1, stripFirstH1 } from '../src/utils/markdownTitle.js'
import { fmtBytes, fmtDuration, fmtReadMinutes, toMs } from '../src/utils/format.js'

describe('dawnnet utils', () => {
  it('parses valid sha256sum lines and ignores HTML or malformed lines', () => {
    const h1 = 'A'.repeat(64)
    const h2 = '0123456789abcdef'.repeat(4)
    const text = [
      '<!doctype html><html><body>not sums</body></html>',
      `${h1}  dawnnet-linux-amd64`,
      `${h2} *dawnnet-windows-amd64.exe`,
      'short  invalid-file',
      '',
    ].join('\n')
    assert.deepEqual(parseSums(text), {
      'dawnnet-linux-amd64': h1.toLowerCase(),
      'dawnnet-windows-amd64.exe': h2,
    })
  })

  it('builds consistent platform filenames and download URLs', () => {
    assert.equal(DAWNNET_PLATFORMS.length, 5)
    const win = DAWNNET_PLATFORMS.find((p) => p.os === 'windows')
    assert.equal(isAvailable(win), true)
    assert.equal(dawnnetFile(win), 'dawnnet-windows-amd64.exe')
    assert.ok(dawnnetUrl(win).endsWith(`/${DAWNNET_VERSION}/dawnnet-windows-amd64.exe`))
    assert.equal(sumsUrl(), `/dawnnet/${DAWNNET_VERSION}/SHA256SUMS`)
  })
})

describe('chatAttach utils', () => {
  it('detects image files and infers upload MIME from extension when missing', () => {
    assert.equal(isImageFile({ name: 'photo.HEIC', type: '' }), true)
    assert.equal(isImageFile({ name: 'notes.txt', type: 'text/plain' }), false)
    assert.equal(uploadMime({ name: 'photo.HEIC', type: '' }), 'image/heic')
    assert.equal(uploadMime({ name: 'a.jpg', type: 'image/jpeg' }), 'image/jpeg')
    assert.equal(uploadMime({ name: 'a.bin', type: '' }), undefined)
  })

  it('normalizes pasted text and decides when to convert to attachment', () => {
    assert.equal(normalizePastedText('a\r\nb\rc'), 'a\nb\nc')
    assert.equal(shouldAttachPastedText('   \n\t  '), false)
    assert.equal(shouldAttachPastedText('short text'), false)
    assert.equal(shouldAttachPastedText('a'.repeat(1001)), true)
    assert.equal(shouldAttachPastedText(Array(21).fill('line').join('\n')), true)
    assert.equal(shouldAttachPastedText('你'.repeat(3000), 5000), true)
  })

  it('names pasted generic screenshots with timestamp and keeps normal names', () => {
    assert.match(displayName({ name: 'image.png', type: 'image/png' }, true), /^截图-.*\.png$/)
    assert.equal(displayName({ name: 'report.pdf', type: 'application/pdf' }, true), 'report.pdf')
    assert.equal(displayName({ name: 'image.png', type: 'image/png' }, false), 'image.png')
  })

  it('strips APP1 Exif while preserving non-1 orientation and rejects non-JPEG', () => {
    assert.equal(stripJpegBytes(new Uint8Array([0x89, 0x50, 0x4e, 0x47]).buffer), null)
    // Minimal JPEG with APP1 Exif (Orientation=6) + SOS + EOI
    const exif = new Uint8Array([
      0xff, 0xd8, 0xff, 0xe1, 0x00, 0x22, 0x45, 0x78, 0x69, 0x66, 0x00, 0x00, 0x4d, 0x4d, 0x00,
      0x2a, 0x00, 0x00, 0x00, 0x08, 0x00, 0x01, 0x01, 0x12, 0x00, 0x03, 0x00, 0x00, 0x00, 0x01,
      0x00, 0x06, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xff, 0xda, 0x00, 0x02, 0xff, 0xd9,
    ])
    const stripped = stripJpegBytes(exif.buffer)
    assert.ok(stripped instanceof Uint8Array)
    assert.equal(stripped[0], 0xff)
    assert.equal(stripped[1], 0xd8)
    // Orientation tag value 6 preserved in rebuilt minimal Exif APP1
    assert.equal(stripped[2], 0xff)
    assert.equal(stripped[3], 0xe1)
    assert.equal(stripped[31], 6)
  })
})

describe('frontmatter and markdownTitle utils', () => {
  it('parses YAML frontmatter subset and strips BOM', () => {
    const md =
      '\uFEFF---\ntitle: "Hello \\"World\\""\npublished: true\ntags: [a, b]\n---\n\n# Body\n'
    const { meta, body } = parseFrontmatter(md)
    assert.deepEqual(meta, { title: 'Hello "World"', published: true, tags: ['a', 'b'] })
    assert.equal(body, '# Body\n')
    assert.deepEqual(parseFrontmatter('---\nunclosed: 1\nbody'), {
      meta: {},
      body: '---\nunclosed: 1\nbody',
    })
  })

  it('extracts and strips first H1 while ignoring fenced code blocks', () => {
    const md = '```sh\n# not a heading\n```\n\n# Real Title\n\nParagraph\n# Second\n'
    assert.equal(firstH1(md), 'Real Title')
    assert.equal(stripFirstH1(md), '```sh\n# not a heading\n```\n\nParagraph\n# Second\n')
  })
})

describe('format utils', () => {
  it('formats byte sizes, timestamps, read minutes, and durations', () => {
    assert.equal(fmtBytes(0), '0 B')
    assert.equal(fmtBytes(1536), '2 KB')
    assert.equal(fmtBytes(5 * 1024 * 1024), '5.00 MB')
    assert.equal(toMs(1700000000), 1700000000000)
    assert.equal(toMs(1700000000000), 1700000000000)
    assert.ok(Number.isNaN(toMs('')))
    assert.equal(fmtReadMinutes(100), 1)
    assert.equal(fmtReadMinutes(900), 3)
    assert.equal(fmtDuration(90060), '1 天 1 小时')
  })
})
