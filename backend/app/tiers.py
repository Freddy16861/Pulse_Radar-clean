"""Source tiers: how first-hand a source is, used to weight ranking and brief candidates.

T1 official first-hand (OpenAI/DeepMind/Hugging Face blogs, official Instagram accounts);
T1_5 official channels and quasi-official pages (a project's own GitHub repo or model card);
T2 media, communities and individuals; HOT hot lists, which say "people are looking at this now"
but carry no publisher. Multi-feed sources can tier each feed or account in config_json.

The tiers and their spacing follow KKKKhazix/AIHOT industry/selection.ts (MIT License,
Copyright (c) 2026 数字生命卡兹克): its selection thresholds are T1 60, T1_5 65, T2 76 on a
0–100 score, i.e. an official source needs 16 (T1) or 11 (T1_5) points less. Here the same gap
is added to the digest's relevance once, instead of a second, independent scoring pass.
"""
from urllib.parse import urlsplit

TIERS = ('T1', 'T1_5', 'T2', 'HOT')
TIER_LABELS = {'T1': '官方一手', 'T1_5': '官方账号/准官方', 'T2': '媒体与个人', 'HOT': '热榜'}
TIER_BONUS = {'T1': 16, 'T1_5': 11, 'T2': 0, 'HOT': 0}
TIER_PATTERN = '^(T1|T1_5|T2|HOT)$'
# Feeds on these hosts are the publisher's own announcements.
OFFICIAL_HOSTS = ('openai.com', 'deepmind.google', 'blog.google', 'research.google', 'huggingface.co', 'anthropic.com',
                  'ai.meta.com', 'blogs.nvidia.com', 'mistral.ai', 'qwenlm.github.io', 'blogs.microsoft.com')

def host_tier(url):
    host = (urlsplit(url).hostname or '').lower()
    return 'T1' if any(host == h or host.endswith('.' + h) for h in OFFICIAL_HOSTS) else None

def feed_tier(entry, source_tier):
    """A feed/channel/account entry's tier: explicit, else an official host, else the source's tier."""
    return entry.get('tier') or (host_tier(entry['url']) if entry.get('url') else None) or source_tier

def best_tier(tiers):
    """The most first-hand tier among several (an event reported by an official blog and HN is T1)."""
    known = [t for t in tiers if t in TIERS]
    return min(known, key=TIERS.index) if known else None
