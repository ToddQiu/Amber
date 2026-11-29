const TARGET = /^(?:US|HK|CN|KR|FUND|ASSET):[A-Z0-9.^=_-]{1,24}$/;
const COMPANY = /^COMPANY:[a-z0-9_-]{1,80}$/;
function target(value) { return typeof value === 'string' && (TARGET.test(value) || COMPANY.test(value)); }
function timestamp(value) {
  return typeof value === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));
}
function bytes(value) {
  let count = 0;
  for (const char of value) { const code = char.codePointAt(0); count += code < 128 ? 1 : code < 2048 ? 2 : code < 65536 ? 3 : 4; }
  return count;
}
function plain(value) { return !!value && typeof value === 'object' && !Array.isArray(value); }
function assertJson(value, depth = 0) {
  if (depth > 30) throw new Error('文件嵌套过深');
  if (value === null || typeof value === 'boolean' || typeof value === 'string') return;
  if (typeof value === 'number' && Number.isFinite(value)) return;
  if (!plain(value) && !Array.isArray(value)) throw new Error('文件包含无效数据');
  for (const [key, row] of Object.entries(value)) {
    if (['__proto__', 'prototype', 'constructor'].includes(key)) throw new Error('文件包含不安全字段');
    assertJson(row, depth + 1);
  }
}
module.exports = {target, timestamp, bytes, plain, assertJson};
