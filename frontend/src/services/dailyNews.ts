/**
 * 每日新闻服务：从 GitHub raw 地址拉取 daily-news.md 并解析成结构化内容。
 *
 * 数据来源：Daily News Report workflow 每天生成 docs/daily-news.md 并 push 回仓库，
 * 前端通过 raw.githubusercontent.com 读取（公开仓库无需鉴权）。
 */

const RAW_BASE =
  "https://raw.githubusercontent.com/Dh050416/personal-copilot/main/docs/daily-news.md"

export interface NewsSection {
  /** 区块标题，如「今日十大热点」「AI 相关最新消息」 */
  title: string
  /** 该区块下的条目 */
  items: NewsItem[]
}

export interface NewsItem {
  /** 新闻标题 */
  title: string
  /** 新闻链接（可为空） */
  link: string
}

export interface DailyNews {
  /** 简报日期（从标题解析，如 2026-12-08） */
  date: string
  /** 来源说明行 */
  source: string
  /** 各区块 */
  sections: NewsSection[]
  /** 原始 markdown（兜底展示用） */
  raw: string
}

/** 把一行「标题 —— 链接」解析成 { title, link } */
function parseBulletLine(line: string): NewsItem {
  // 形如：- 标题 —— https://xxx 或 - 标题 - https://xxx 或 - [标题](链接)
  const mdLink = line.match(/\[([^\]]+)\]\(([^)]+)\)/)
  if (mdLink) {
    return { title: mdLink[1].trim(), link: mdLink[2].trim() }
  }
  // 用 —— 或 - 分割标题和链接
  const sep = line.indexOf("——")
  if (sep > 0) {
    const left = line.slice(0, sep).trim()
    const right = line.slice(sep + 2).trim()
    if (/^https?:\/\//.test(right)) {
      return { title: left.replace(/^[-*\s]+/, ""), link: right }
    }
  }
  // 只有标题，没有链接
  return { title: line.replace(/^[-*\s]+/, "").trim(), link: "" }
}

function isUrl(s: string): boolean {
  return /^https?:\/\//.test(s)
}

/** 解析 markdown 全文，拆出日期、来源、各区块。 */
export function parseNewsMarkdown(md: string): DailyNews {
  const lines = md.split("\n")

  let date = ""
  let source = ""
  const sections: NewsSection[] = []
  let current: NewsSection | null = null

  for (const rawLine of lines) {
    const line = rawLine.trim()

    // 主标题：# 每日新闻简报（YYYY-MM-DD）
    const titleMatch = line.match(/^#\s+每日新闻简报[（(]([\d-]+)[）)]/)
    if (titleMatch) {
      date = titleMatch[1]
      continue
    }

    // 来源行：> 来源：...
    if (line.startsWith(">") && line.includes("来源")) {
      source = line.replace(/^>\s*/, "").trim()
      continue
    }

    // 二级标题：## 今日十大热点 / ## AI 相关...
    if (line.startsWith("## ")) {
      current = { title: line.replace(/^##\s*/, "").trim(), items: [] }
      sections.push(current)
      continue
    }

    // 列表项：- / * / 1. 三种格式，如「- 标题 —— 链接」「1. 标题 —— 链接」
    const listMatch = line.match(/^(?:[-*]|\d+\.)\s+(.*)$/)
    if (listMatch && current) {
      const item = parseBulletLine(listMatch[1])
      // 跳过「本日有效结果 N 条」这类说明行
      if (!isUrl(item.link) && item.title.includes("有效结果")) continue
      if (item.title) current.items.push(item)
      continue
    }
  }

  return { date, source, sections, raw: md }
}

/** 拉取并解析每日新闻。失败抛错，由调用方处理。 */
export async function fetchDailyNews(): Promise<DailyNews> {
  const resp = await fetch(`${RAW_BASE}?t=${Date.now()}`, { cache: "no-store" })
  if (!resp.ok) {
    throw new Error(`新闻加载失败（HTTP ${resp.status}），可能今天还未生成。`)
  }
  const md = await resp.text()
  return parseNewsMarkdown(md)
}
