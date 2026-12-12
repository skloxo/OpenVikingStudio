/**
 * 通用标准化格式化工具函数库 (Formatters SSOT)
 * 彻底收口散落各处的 formatBytes 与时间转换，提供严谨防御与单一真相源。
 */

/**
 * 格式化字节大小 (B, KB, MB, GB, TB)
 * @param bytes 字节数值
 * @param decimals 小数点后保留位数，默认 1
 */
export function formatBytes(bytes?: number, decimals = 1): string {
  if (bytes === undefined || Number.isNaN(bytes)) return '--'
  if (bytes === 0) return '0 B'

  const k = 1024
  const dm = decimals < 0 ? 0 : decimals
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  const i = Math.floor(Math.log(Math.abs(bytes)) / Math.log(k))
  const index = Math.min(i, sizes.length - 1)

  const value = (bytes / Math.pow(k, index)).toFixed(dm)
  return `${value} ${sizes[index]}`
}
