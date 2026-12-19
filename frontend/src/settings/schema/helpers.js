// 设置字段描述的构造器。纯数据，不依赖 Vue，浏览器与 Node（回环脚本）都能直接 import。
// 字段形状：{ key, label, kind: 'number'|'switch'|'radio'|'text', unit, min, max, factor, precision, tip, options }
// min / max 与 factor 都以「存储单位」计（字节项即字节），表单按 factor 换成 KiB / MiB / GiB 显示。
export const BYTE_UNITS = { KiB: 1024, MiB: 1048576, GiB: 1073741824 }

export const num = (key, label, unit, min, max, extra = {}) => ({
  key,
  label,
  kind: 'number',
  unit,
  min,
  max,
  factor: 1,
  precision: 0,
  ...extra,
})

// 字节项：存储的是字节，按 unit 换算显示，最多两位小数。
export const bytes = (key, label, unit, min, max, extra = {}) => ({
  key,
  label,
  kind: 'number',
  unit,
  min,
  max,
  factor: BYTE_UNITS[unit],
  precision: 2,
  ...extra,
})

export const toggle = (key, label, extra = {}) => ({
  key,
  label,
  kind: 'switch',
  min: 0,
  max: 1,
  ...extra,
})

export const ATTACH_MODES = [
  { value: 0, label: '关闭' },
  { value: 1, label: '仅图片' },
  { value: 2, label: '图片与文件' },
]
export const radio = (key, label, options, extra = {}) => ({
  key,
  label,
  kind: 'radio',
  options,
  min: options[0].value,
  max: options[options.length - 1].value,
  ...extra,
})

export const text = (key, label, extra = {}) => ({ key, label, kind: 'text', ...extra })

export const QUOTA_NOTE = '来源指同一 IP；每天的额度按 UTC 日期计，北京时间 08:00 重置。'

// 一个 schema 里全部字段（含各层）。
export const fieldsOf = (schema) => schema.groups.flatMap((g) => g.fields)
