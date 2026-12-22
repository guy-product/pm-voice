"""Weights, quote checks and theme scores. The report's sliders run the same math in JavaScript
(report_template.html, function score); tests/test_voice.py checks the two agree."""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import date

TYPES = {
    "pain": "Pain point",
    "request": "Feature request",
    "bug": "Bug",
    "workaround": "Workaround",
    "question": "Question",
    "objection": "Objection",
    "blocker": "Deal blocker",
    "churn_risk": "Churn risk",
    "competitor": "Competitor mention",
    "praise": "Praise",
    "promise": "Promise made",
    "poc_criterion": "POC success criterion",
}
# Types a customer says. A rep repeating them is "relayed" and weighs less.
CUSTOMER_TYPES = {"pain", "request", "bug", "workaround", "question", "objection", "blocker", "churn_risk", "praise"}
# Types that rank themes. The rest have their own views.
RANKED_TYPES = {"pain", "request", "bug", "workaround", "objection", "blocker", "churn_risk", "question"}
# Types that name something missing or wrong. A lost deal's gap counts as shared only when a customer says one of these.
GAP_TYPES = {"blocker", "churn_risk", "request", "pain", "objection"}
STAGES = ["customer", "poc", "prospect", "churned", "lost"]
# A theme raised by several accounts is flagged when one of them gives more than this share of its score.
LOUD_SHARE = 0.6

DEFAULT_WEIGHTS = {
    "revenue": 3,            # 0-5: how much ARR (or POC/prospect potential) lifts an account
    "tier": 2,               # 0-5: how much tier 1 lifts an account over the lowest tier
    "half_life_days": 90,    # a mention loses half its weight after this many days; 0 = never fades
    "severity": 3,           # 0-5: how much a severe item outweighs a minor one
    "depth": 0.3,            # 0-1: extra weight when one account repeats a theme (log scale)
    "relayed": 0.5,          # 0-1: weight of a customer point a rep repeated, against the customer's own words
    "stage": {"customer": 1.0, "poc": 0.9, "prospect": 0.6, "churned": 0.4, "lost": 0.5},
    "source": {"call": 1.0, "email": 1.0, "slack": 0.8, "ticket": 0.7, "note": 0.6},
    "type": {"pain": 1.0, "request": 1.0, "bug": 0.8, "workaround": 1.0, "objection": 0.8,
             "blocker": 1.5, "churn_risk": 1.5, "question": 0.4},
}


FACTORS = ["revenue", "tier", "stage", "recency", "severity", "channel"]


def apply_weigh_on(w: dict, weigh_on: list | None) -> dict:
    """Turn off every factor the user chose not to weigh on. None means all are on.
    With nothing picked, item types count the same too: every mention counts the same."""
    if weigh_on is None:
        return w
    on = set(weigh_on)
    if "revenue" not in on:
        w["revenue"] = 0
    if "tier" not in on:
        w["tier"] = 0
    if "stage" not in on:
        w["stage"] = {k: 1.0 for k in w["stage"]}
    if "recency" not in on:
        w["half_life_days"] = 0
    if "severity" not in on:
        w["severity"] = 0
    if "channel" not in on:
        w["source"] = {k: 1.0 for k in w["source"]}
    if not on:
        w["type"] = {k: 1.0 for k in w["type"]}
    return w


def merged_weights(cfg_weights: dict | None) -> dict:
    w = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_WEIGHTS.items()}
    for k, v in (cfg_weights or {}).items():
        if isinstance(v, dict) and isinstance(w.get(k), dict):
            w[k].update(v)
        else:
            w[k] = v
    return w


# ---------- quote check ----------

_TRANS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                        "\u00a0": " ", "\u2026": "..."})


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").translate(_TRANS).lower()
    s = re.sub(r"\s+", " ", s)
    return s.strip(" .,;:!?\"'")


def whole_words(q: str, text: str) -> bool:
    """q stands in text and cuts no word at either end ("able to" is not in "unable to")."""
    start = r"(?<!\w)(?<!\w')" if q[0].isalnum() else ""
    end = r"(?!\w|'\w)" if q[-1].isalnum() else ""
    return re.search(start + re.escape(q) + end, text) is not None


def find_quote(quote: str, turns: list[dict], rank=None) -> tuple[int, str]:
    """Return (turn index, reason). The quote must sit inside one turn, word for word
    (case, spacing and curly quotes aside). No ellipses: a quote stitched from two places is refused.
    When several turns hold it, rank(turn) picks the lowest; without rank, the first."""
    q = norm(quote)
    if not q:
        return -1, "empty quote"
    if "..." in q:
        return -1, "quote joins two places with an ellipsis"
    if len(q.split()) < 3:
        return -1, "quote shorter than 3 words"
    near = [i for i, t in enumerate(turns) if q in norm(t.get("text", ""))]
    hits = [i for i in near if whole_words(q, norm(turns[i]["text"]))]
    if hits:
        return min(hits, key=lambda i: rank(turns[i])) if rank else hits[0], ""
    if near:
        return -1, "quote starts or ends in the middle of a word"
    whole = norm(" ".join(t.get("text", "") for t in turns))
    if q in whole:
        return -1, "quote runs across two speaker turns"
    return -1, "quote not found in the source"


# ---------- accounts ----------

def account_values(accounts: dict, w: dict) -> dict:
    """value = stage weight x (1 + revenue x ARR share + tier x tier share)."""
    money = {a: (r.get("arr") or r.get("potential_arr") or 0) for a, r in accounts.items()}
    top = max(money.values() or [0]) or 1
    tiers = [r.get("tier") for r in accounts.values() if r.get("tier")]
    lo, hi = (min(tiers), max(tiers)) if tiers else (1, 1)
    out = {}
    for a, r in accounts.items():
        tier_share = 0.0
        if r.get("tier") and hi > lo:
            tier_share = (hi - r["tier"]) / (hi - lo)
        elif r.get("tier"):
            tier_share = 1.0
        base = 1 + w["revenue"] * money[a] / top + w["tier"] * tier_share
        out[a] = round(w["stage"].get(r.get("stage", "customer"), 1.0) * base, 6)
    return out


def recency(item_date: str, today: date, half_life: float) -> float:
    if not half_life or not item_date:
        return 1.0
    try:
        age = (today - date.fromisoformat(item_date)).days
    except ValueError:
        return 1.0
    return 0.5 ** (max(age, 0) / half_life)


def item_weight(it: dict, w: dict, today: date) -> float:
    sev = int(it.get("severity") or 2)
    sev_mult = 1 + (sev - 1) * w["severity"] / 5
    rel = w["relayed"] if it.get("relayed") else 1.0
    return (w["type"].get(it["type"], 1.0) * sev_mult * rel * w["source"].get(it.get("kind", ""), 1.0)
            * recency(it.get("date", ""), today, w["half_life_days"]))


def score_themes(items: list[dict], accounts: dict, w: dict, today: date) -> list[dict]:
    """Theme score = sum over distinct accounts of account value x its best mention x (1 + depth x log2(mentions)).
    One account counts once per theme however many calls, emails and threads repeat it."""
    vals = account_values(accounts, w)
    by_theme: dict[str, dict[str, list]] = {}
    for it in items:
        if it["type"] not in RANKED_TYPES:
            continue
        by_theme.setdefault(it["theme"], {}).setdefault(it.get("account") or "(unassigned)", []).append(it)
    rows = []
    for theme, per_acct in by_theme.items():
        total, arr, pipeline, contrib = 0.0, 0, 0, {}
        for acct, its in per_acct.items():
            best = max(item_weight(i, w, today) for i in its)
            c = vals.get(acct, 0.5) * best * (1 + w["depth"] * math.log2(len(its)))
            contrib[acct] = c
            total += c
            rec = accounts.get(acct, {})
            if rec.get("stage") in ("customer",):
                arr += rec.get("arr") or 0
            elif rec.get("stage") in ("poc", "prospect"):
                pipeline += rec.get("potential_arr") or 0
        mentions = sum(len(v) for v in per_acct.values())
        top_share = max(contrib.values()) / total if total else 0
        rows.append({
            "theme": theme, "score": total, "accounts": len(per_acct), "mentions": mentions,
            "arr": arr, "pipeline": pipeline, "contrib": contrib,
            "last": max(i.get("date", "") for v in per_acct.values() for i in v),
            "loud": len(per_acct) > 1 and top_share > LOUD_SHARE, "top_share": round(top_share, 4),
            "top_account": max(contrib, key=contrib.get) if contrib else "",
        })
    rows.sort(key=lambda r: (-r["score"], r["theme"]))
    return rows
