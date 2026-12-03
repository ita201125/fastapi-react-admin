import { t } from '@admin/i18n'

/**
 * 用户批量删除是**逐条 DELETE**（后端没有批量接口），会部分成功。
 *
 * 部分失败时要把**成功的那些 id** 带出去：页面只把它们从选中里剔除，失败的留着选中，
 * 用户能直接再点一次批量删除重试。原来要么全清（失败的也没了，得重新勾），
 * 要么全留（已删的再发一遍，又弹一次「n 项删除失败」）（#501 评审）。
 */
export class BulkDeleteError extends Error {
  /** 已经删掉的 id —— 页面从选中里剔除它们 */
  readonly succeeded: string[]

  constructor(message: string, succeeded: string[]) {
    super(message)
    this.name = 'BulkDeleteError'
    this.succeeded = succeeded
  }
}

/** 把逐条删除的结果对回 id；有失败就抛 `BulkDeleteError`（带上成功的那些） */
export function settleBulkDelete(ids: readonly string[], results: readonly PromiseSettledResult<unknown>[]): void {
  const succeeded = ids.filter((_, i) => results[i]?.status === 'fulfilled')
  const failed = ids.length - succeeded.length
  if (failed > 0) {
    throw new BulkDeleteError(t('{{failed}} / {{total}} 项删除失败', { failed, total: ids.length }), succeeded)
  }
}
