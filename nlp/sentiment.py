"""
nlp/sentiment.py — CytrusBot
VADER-based sentiment scoring for scraped headlines/text.
Returns a compound score from -1.0 (very negative) to +1.0 (very positive),
matching NewsLog.sentiment_score and Signal.sentiment_score in the schema.

VADER is a lexicon/rule-based scorer tuned for short, informal text —
good fit for headlines, not a replacement for a real financial-NLP model.
Treat this as the v1 baseline; Gemini-based scoring (you already have
GEMINI_API_KEY wired in config.py) is a reasonable upgrade path later
if VADER's accuracy on financial headlines turns out too noisy.
"""

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

# One shared instance — VADER's lexicon load isn't free, don't recreate
# this per call.
_analyzer = SentimentIntensityAnalyzer()


def analyze_sentiment(text: str) -> float:
    """Compound sentiment score for `text`, range -1.0 to +1.0.
    Empty/whitespace-only text returns 0.0 (neutral) rather than raising —
    scraped summaries are occasionally blank."""
    if not text or not text.strip():
        return 0.0
    return _analyzer.polarity_scores(text)["compound"]
