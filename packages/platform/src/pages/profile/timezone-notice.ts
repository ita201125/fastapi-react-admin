/**
 * 个人中心时区下面那行提示该说什么。
 *
 * 🔴 比的是**实际生效**的显示时区（`getDisplayTimeZone()`），不是存的那个（#501 评审）。
 * 存的时区这台设备的 `Intl` 不认识时，`setDisplayTimeZone` 已经回落到系统时区（#494），
 * 这时还写「界面按上面选的显示」就是在说假话。
 *
 * - `unsupported`：存的和生效的不一样 = 回落了
 * - `mismatch`：生效的就是存的，但和这台设备的系统时区不同（原来那条提示）
 */
export function timezoneNotice(
  saved: string | null | undefined,
  effective: string,
  browser: string | null
): 'unsupported' | 'mismatch' | null {
  if (!saved) return null
  if (saved !== effective) return 'unsupported'
  if (browser && browser !== effective) return 'mismatch'
  return null
}
