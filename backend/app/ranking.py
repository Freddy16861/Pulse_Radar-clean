from datetime import datetime,timezone
import re

AI = re.compile(r'\b(ai|llm|agent|agents|model|models|deepseek|gemini|gpt|claude|codex|transformers|diffusion|embedding|inference|minicpm|qwen|muse|flux)\b|人工智能|大模型|智能体',re.I)

def score(event,platforms,ranks):
    age=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(event.first_seen_at)).total_seconds()/3600)
    freshness=round(max(0,100-age*2))
    insight=event.insight_json or {}
    # Prefer the AI digest's relevance to the channel; fall back to the keyword heuristic.
    relevance=insight['relevance'] if 'relevance' in insight else 95 if AI.search(event.title) else 75 if {'huggingface','youtube','rss'} & set(platforms) else 35 if 'github' in platforms else 10
    trend=max((max(0,100-rank*3) for rank in ranks),default=None)
    priority=round(.3*freshness+.5*relevance+.2*(trend if trend is not None else 50))
    return {'priority':priority,'freshness':freshness,'creator_fit':relevance,'trend_strength':trend,'source_credibility':None,'video_potential':None,'confidence':'low','basis':('首次发现距今时间 + 榜位 + AI 加工的频道相关度' if 'relevance' in insight else '首次发现距今时间 + 榜位 + AI/科技关键词')+'；缺少独立可信度评估。不是爆款概率。'}
