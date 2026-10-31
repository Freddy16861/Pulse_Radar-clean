import { t, tOr } from './i18n'

// Source tiers (backend/app/tiers.py).
export const TIER_IDS = ['T1', 'T1_5', 'T2', 'HOT']
export const tierName = (id: string) => tOr(`tier.${id}`, id)
export const relationName = (id: string) => tOr(`rel.${id}`, id)
export const statusName = (id: string, fallback = id) => tOr(`status.${id}`, fallback)
// Fixed enums the backend sends as Chinese words (digest.py CATEGORIES) or English ids (research.py claim status).
export const catName = (c: string) => tOr(`cat.${c}`, c)
export const claimStatus = (s: string) => tOr(`claim.${s}`, s)
export const errorText = (code: string) => tOr(`err.${code}`, code)

const BRANDS: Record<string, string> = { hackernews: 'Hacker News', github: 'GitHub', huggingface: 'Hugging Face', v2ex: 'V2EX', youtube: 'YouTube', rss: 'RSS', reddit: 'Reddit', x: 'X', instagram: 'Instagram', facebook: 'Facebook', tiktok: 'TikTok' }
const PLATFORM_IDS = ['hackernews', 'github', 'huggingface', 'v2ex', 'bilibili', 'youtube', 'zhihu', 'rss', 'reddit', 'x', 'instagram', 'facebook', 'tiktok', 'web', 'weibo', 'douyin', 'toutiao', 'baidu', 'juejin']
// Platform names in the current language; evaluated on every render.
export const getPlatforms = (): Record<string, string> => Object.fromEntries(PLATFORM_IDS.map(id => [id, tOr(`plat.${id}`, BRANDS[id] ?? id)]))

// Lists in prose ("a、b" / "a, b").
export const joinList = (items: string[]) => items.join(t('sep'))

// Large counts in the units each language reads naturally.
export const compact = (n: number) => t('fmt.compact', { n })
