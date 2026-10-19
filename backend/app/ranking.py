from datetime import datetime,timezone
import re
from .tiers import TIER_BONUS, TIER_LABELS, best_tier

AI = re.compile(r'\b(ai|llm|agent|agents|model|models|deepseek|gemini|gpt|claude|codex|transformers|diffusion|embedding|inference|minicpm|qwen|muse|flux)\b|人工智能|大模型|智能体',re.I)

def score(event,platforms,ranks,tiers=()):
    age=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(event.first_seen_at)).total_seconds()/3600)
    freshness=round(max(0,100-age*2))
    insight=event.insight_json or {}
    # Prefer the AI digest's relevance to the channel; fall back to the keyword heuristic.
    relevance=insight['relevance'] if 'relevance' in insight else 95 if AI.search(event.title) else 75 if {'huggingface','youtube','rss'} & set(platforms) else 35 if 'github' in platforms else 10
    # Source tier (tiers.py): an official first-hand report needs fewer relevance points, once, not a second scoring pass.
    tier=best_tier(tiers)
    credible=min(100,relevance+TIER_BONUS.get(tier,0))
    trend=max((max(0,100-rank*3) for rank in ranks),default=None)
    priority=round(.3*freshness+.5*credible+.2*(trend if trend is not None else 50))
    return {'priority':priority,'freshness':freshness,'creator_fit':relevance,'trend_strength':trend,'source_credibility':TIER_LABELS.get(tier),'tier':tier,'video_potential':None,'confidence':'low','basis':('首次发现距今时间 + 榜位 + AI 加工的频道相关度' if 'relevance' in insight else '首次发现距今时间 + 榜位 + AI/科技关键词')+'；信源等级加分（官方一手 +16、准官方 +11）。不是爆款概率。'}
