import { describe, expect, it } from 'vitest'
import { leadSignal, metricText } from './signals'
import { setLanguage } from './i18n'

setLanguage('zh-CN')

describe('metricText', () => {
  it('shows only the counts a platform reported, compacted in Chinese units', () => {
    expect(metricText({ platform: 'github', metrics: { stars_today: 1234, stars: 56789 } })).toEqual(['今日 +1,234 星', '共 5.7万 星'])
    expect(metricText({ platform: 'tiktok', metrics: { playCount: 230000000 } })).toEqual(['播放 2.3亿'])
    expect(metricText({ platform: 'hackernews', metrics: { comments: 12 } })).toEqual(['12 评论'])
    expect(metricText({ platform: 'reddit', metrics: { points: 12000, comments: 45 } })).toEqual(['1.2万 分', '45 评论'])
  })
  it('omits unknown platforms and missing metrics', () => {
    expect(metricText({ platform: 'unknown', metrics: { points: 1 } })).toEqual([])
    expect(metricText({ platform: 'weibo' })).toEqual([])
  })
})

describe('leadSignal', () => {
  it('prefers the first signal with a summary, else the first one', () => {
    const a = { platform: 'x' }, b = { platform: 'rss', summary: 'text' }
    expect(leadSignal([a, b])).toBe(b)
    expect(leadSignal([a])).toBe(a)
  })
})

describe('metricText in English', () => {
  it('uses K/M/B units', () => {
    setLanguage('en')
    expect(metricText({ platform: 'github', metrics: { stars_today: 1234, stars: 56789 } })).toEqual(['+1.2K stars today', '56.8K stars'])
    expect(metricText({ platform: 'tiktok', metrics: { playCount: 230000000 } })).toEqual(['230.0M plays'])
    setLanguage('zh-CN')
  })
})
