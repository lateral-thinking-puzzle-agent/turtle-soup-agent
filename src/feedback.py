"""Parse only the public binary Host protocol."""
import re

def feedback_kind(response):
    text = response.strip()
    if text.startswith('```') and text.endswith('```'):
        text = text[3:-3].strip()
    text = re.sub(r'^(?:回答|Response)\s*\d*\s*[:：]\s*', '', text, flags=re.I)
    text = text.strip().rstrip('。.!！').strip().casefold()
    if text in ('是', '是的', '对', '正确', 'yes'):
        return 'yes'
    if text in ('不是', '否', '不', '不对', '错误', 'no'):
        return 'no'
    if text in ('与此无关', '无关', 'irrelevant'):
        return 'irrelevant'
    return 'unknown'
