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
    bilibili: [[has('view'), () => `播放 ${compact(m.view)}`], [has('like'), () => `点赞 ${compact(m.like)}`], [has('heat'), () => `热度 ${compact(m.heat)}`]],
    weibo: [[has('heat'), () => `热度 ${compact(m.heat)}`]],
    douyin: [[has('hot_value'), () => `热度 ${compact(m.hot_value)}`], [has('video_count'), () => `${m.video_count} 个视频`]],
    toutiao: [[has('heat'), () => `热度 ${compact(m.heat)}`]],
    juejin: [[has('view'), () => `阅读 ${compact(m.view)}`], [has('like'), () => `${m.like} 赞`], [has('collect'), () => `${m.collect} 收藏`]],
    v2ex: [[has('replies'), () => `${m.replies} 回复`]],
    zhihu: [[has('heat'), () => `热度 ${compact(m.heat)}`], [has('answers'), () => `${m.answers} 回答`]],
    youtube: [[has('views'), () => `播放 ${compact(m.views)}`]],
    x: [[has('posts'), () => `${compact(m.posts)} 帖`], [has('tweets'), () => `${compact(m.tweets)} 帖`]],
    instagram: [[has('play_count'), () => `播放 ${compact(m.play_count)}`], [has('like_count'), () => `${compact(m.like_count)} 赞`], [has('comment_count'), () => `${compact(m.comment_count)} 评论`]],
    facebook: [[has('reactions'), () => `${compact(m.reactions)} 赞`], [has('comments'), () => `${compact(m.comments)} 评论`], [has('shares'), () => `${compact(m.shares)} 分享`]],
    tiktok: [[has('playCount'), () => `播放 ${compact(m.playCount)}`], [has('diggCount'), () => `${compact(m.diggCount)} 赞`], [has('commentCount'), () => `${compact(m.commentCount)} 评论`]],
  }[signal.platform] as [boolean, () => string][] || []
  return parts.filter(([ok]) => ok).map(([, text]) => text())
}

export const leadSignal = <T extends SignalInfo>(signals: T[]) => signals.find(s => s.summary) || signals[0]
