/**
 * 断点续传的本地记录：「这个文件已经开过一个分片会话，upload_id 是多少」。
 *
 * 刷新 / 关掉标签页之后 `File` 对象就没了，只能让用户重新选同一个文件 —— 靠指纹（名字 + 大小 + 修改时间）
 * 认出来，再去后端问那个会话还活着没有、传到哪几片了。会话本身在服务端（24 小时没动静就过期），
 * 这里只存一个指针，丢了也只是「从头传」，不会传错。
 *
 * localStorage 可能不可用（隐私模式 / 被禁），读写全部 try/catch，失败就当没有续传记录。
 */
export interface ResumeEntry {
  upload_id: string
  name: string
  size: number
  lastModified: number
  /** 浮窗里显示的来源（「文件管理」「附件」） */
  source?: string
  public?: boolean
  /** 传完要挂到的业务对象（附件面板），续传完成后补挂载（#495） */
  attach?: { target_type: string; target_id: string }
  /**
   * 发起方有业务收尾（`onDone`）、但它存不进来（公告草稿里的附件：公告还没保存，没有 id 可挂）。
   * 续传完成后要明说「只进了文件管理，请回原页面重新添加」，不能显示成成功就完了
   */
  needsReattach?: boolean
  created_at: number
}

/**
 * 续传完成后要补做什么（#495）。浮窗「继续」时原来的 `onDone` 已经随刷新没了，
 * 续传记录里只剩数据：有挂载目标就补挂，有收尾却没目标就提示回原页面。
 */
export function resumeFollowUp(
  entry: Pick<ResumeEntry, 'attach' | 'needsReattach'>
): { kind: 'attach'; target: { target_type: string; target_id: string } } | { kind: 'reattach' } | null {
  if (entry.attach) return { kind: 'attach', target: entry.attach }
  if (entry.needsReattach) return { kind: 'reattach' }
  return null
}

const KEY = 'admin:uploads:resume'
/** 和服务端会话的过期时间（FILE_MULTIPART_EXPIRE_SECONDS，默认 24h）对齐；过了就不必再去问 */
const MAX_AGE_MS = 24 * 3600 * 1000

export function fingerprint(file: Pick<File, 'name' | 'size' | 'lastModified'>): string {
  return `${file.name}|${file.size}|${file.lastModified}`
}

/**
 * 🔴 `globalThis.localStorage` 必须在 `try` **里面**取（#495）。
 *
 * Chrome「阻止所有 Cookie」、沙箱 iframe 下，**读这个属性本身**就抛 SecurityError。
 * 原来写成默认参数 `storage = globalThis.localStorage`，默认参数在函数体的 `try` 之外求值，
 * 于是 get / set / list 全抛，分片上传一片都不传 —— 和文件头「失败就当没有续传记录」正相反。
 */
function readAll(key: string, storage?: Storage): Record<string, ResumeEntry> {
  try {
    const raw = (storage ?? globalThis.localStorage)?.getItem(key)
    const all = raw ? (JSON.parse(raw) as Record<string, ResumeEntry>) : {}
    const now = Date.now()
    for (const [fp, entry] of Object.entries(all)) {
      if (!entry || typeof entry.upload_id !== 'string' || now - entry.created_at > MAX_AGE_MS) delete all[fp]
    }
    return all
  } catch {
    return {}
  }
}

function writeAll(key: string, all: Record<string, ResumeEntry>, storage?: Storage): void {
  try {
    const target = storage ?? globalThis.localStorage
    if (Object.keys(all).length === 0) target?.removeItem(key)
    else target?.setItem(key, JSON.stringify(all))
  } catch {
    /* 存不下就算了：最坏是刷新之后从头传 */
  }
}

/**
 * 按用户分键之前的无归属记录：不能安全地认领给当前用户，也不能留着（里面有上一个人的文件名）—— 直接删。
 * 默认存储每个页面会话只删一次；测试传进来的存储每次都删。
 */
let legacyDropped = false
function dropLegacy(storage?: Storage): void {
  if (!storage && legacyDropped) return
  try {
    const target = storage ?? globalThis.localStorage
    target?.removeItem(KEY)
    if (!storage) legacyDropped = true
  } catch {
    /* 存储不可用就没有旧记录可删 */
  }
}

export function createResumeStore(userId: string, storage?: Storage) {
  dropLegacy(storage)
  const key = `${KEY}:${encodeURIComponent(userId)}`
  return {
    get: (fp: string): ResumeEntry | undefined => readAll(key, storage)[fp],
    set: (fp: string, entry: ResumeEntry): void => writeAll(key, { ...readAll(key, storage), [fp]: entry }, storage),
    remove: (fp: string): void => {
      const all = readAll(key, storage)
      delete all[fp]
      writeAll(key, all, storage)
    },
    list: (): Array<[string, ResumeEntry]> => Object.entries(readAll(key, storage)),
  }
}

export type ResumeStore = ReturnType<typeof createResumeStore>
