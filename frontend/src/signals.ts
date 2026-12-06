import { t } from './i18n'
import { compact } from './labels'

export type SignalInfo = { platform: string; summary?: string | null; byline?: string | null; metrics?: Record<string, number>; rank?: number }

// Real engagement counts as reported by each platform; unknown values are simply omitted.
export function metricText(signal: SignalInfo): string[] {
  const m = signal.metrics || {}
  const has = (key: string) => typeof m[key] === 'number'
  const k = (key: string, value: number | string) => () => t(`m.${key}`, { n: value })
  const parts: [boolean, () => string][] = {
    hackernews: [[has('points'), k('points', m.points)], [has('comments'), k('comments', m.comments)]],
    github: [[has('stars_today'), k('starsToday', compact(m.stars_today))], [has('stars'), k('stars', compact(m.stars))]],
    huggingface: [[has('likes'), k('likes', compact(m.likes))], [has('downloads'), k('downloads', compact(m.downloads))]],
    bilibili: [[has('view'), k('plays', compact(m.view))], [has('like'), k('thumbs', compact(m.like))], [has('heat'), k('heat', compact(m.heat))]],
    weibo: [[has('heat'), k('heat', compact(m.heat))]],
    douyin: [[has('hot_value'), k('heat', compact(m.hot_value))], [has('video_count'), k('videos', m.video_count)]],
    toutiao: [[has('heat'), k('heat', compact(m.heat))]],
    juejin: [[has('view'), k('reads', compact(m.view))], [has('like'), k('likes', m.like)], [has('collect'), k('collects', m.collect)]],
    v2ex: [[has('replies'), k('replies', m.replies)]],
    zhihu: [[has('heat'), k('heat', compact(m.heat))], [has('answers'), k('answers', m.answers)]],
    youtube: [[has('views'), k('plays', compact(m.views))]],
    reddit: [[has('points'), k('points', compact(m.points))], [has('comments'), k('comments', compact(m.comments))]],
    x: [[has('posts'), k('posts', compact(m.posts))], [has('tweets'), k('posts', compact(m.tweets))]],
    instagram: [[has('play_count'), k('plays', compact(m.play_count))], [has('like_count'), k('likes', compact(m.like_count))], [has('comment_count'), k('comments', compact(m.comment_count))]],
    facebook: [[has('reactions'), k('likes', compact(m.reactions))], [has('comments'), k('comments', compact(m.comments))], [has('shares'), k('shares', compact(m.shares))]],
    tiktok: [[has('playCount'), k('plays', compact(m.playCount))], [has('diggCount'), k('likes', compact(m.diggCount))], [has('commentCount'), k('comments', compact(m.commentCount))]],
  }[signal.platform] as [boolean, () => string][] || []
  return parts.filter(([ok]) => ok).map(([, text]) => text())
}

export const leadSignal = <T extends SignalInfo>(signals: T[]) => signals.find(s => s.summary) || signals[0]
