export type SignalInfo = { platform: string; summary?: string | null; byline?: string | null; metrics?: Record<string, number>; rank?: number }

const compact = (n: number) => n >= 1e8 ? `${(n / 1e8).toFixed(1)}亿` : n >= 1e4 ? `${(n / 1e4).toFixed(1)}万` : n.toLocaleString('zh-CN')

// Real engagement counts as reported by each platform; unknown values are simply omitted.
export function metricText(signal: SignalInfo): string[] {
  const m = signal.metrics || {}
  const has = (key: string) => typeof m[key] === 'number'
  const parts: [boolean, () => string][] = {
    hackernews: [[has('points'), () => `${m.points} 分`], [has('comments'), () => `${m.comments} 评论`]],
    github: [[has('stars_today'), () => `今日 +${compact(m.stars_today)} 星`], [has('stars'), () => `共 ${compact(m.stars)} 星`]],
    huggingface: [[has('likes'), () => `${compact(m.likes)} 赞`], [has('downloads'), () => `${compact(m.downloads)} 下载`]],
    bilibili: [[has('view'), () => `播放 ${compact(m.view)}`], [has('like'), () => `点赞 ${compact(m.like)}`]],
    v2ex: [[has('replies'), () => `${m.replies} 回复`]],
    zhihu: [[has('heat'), () => `热度 ${compact(m.heat)}`], [has('answers'), () => `${m.answers} 回答`]],
    youtube: [[has('views'), () => `播放 ${compact(m.views)}`]],
    x: [[has('hours_trending'), () => `24 小时内在榜 ${m.hours_trending} 小时`], [has('best_rank'), () => `最高第 ${m.best_rank} 位`], [has('tweets'), () => `${compact(m.tweets)} 推文`]],
  }[signal.platform] as [boolean, () => string][] || []
  return parts.filter(([ok]) => ok).map(([, text]) => text())
}

export const leadSignal = <T extends SignalInfo>(signals: T[]) => signals.find(s => s.summary) || signals[0]
