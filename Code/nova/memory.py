"""Memory storage, categorization, retrieval, and automatic saving."""

import datetime
import json
import os
import re
import threading

from . import config, mood, ollama

MEMORY_FILE = config.MEMORY_FILE

# The web server runs requests in multiple threads, so a lock protects the
# in-memory list while it is being read or changed.
_lock = threading.Lock()
_memories = []  # list of {"text", "category", "created"} dictionaries

# Users, the model, and the JSON file may use slightly different names for the
# same category. These aliases let the rest of the code expect one fixed key.
_CATEGORY_ALIASES = {
    "short_term": "short_term",
    "shortterm": "short_term",
    "short": "short_term",
    "temporary": "short_term",
    "temp": "short_term",
    "personal": "personal",
    "profile": "personal",
    "identity": "personal",
    "projects": "projects",
    "project": "projects",
    "work": "work",
    "job": "work",
    "career": "work",
    "education": "education",
    "school": "education",
    "family": "family",
    "relationships": "relationships",
    "relationship": "relationships",
    "friends": "relationships",
    "friend": "relationships",
    "pets": "pets",
    "pet": "pets",
    "health": "health",
    "location": "location",
    "hobbies": "hobbies",
    "hobby": "hobbies",
    "interests": "hobbies",
    "interest": "hobbies",
    "goals": "goals",
    "goal": "goals",
    "skills": "skills",
    "skill": "skills",
    "technology": "technology",
    "tech": "technology",
    "devices": "devices",
    "device": "devices",
    "possessions": "possessions",
    "possession": "possessions",
    "important_dates": "important_dates",
    "important_date": "important_dates",
    "dates": "important_dates",
    "preferences": "preferences",
    "preference": "preferences",
    "prefs": "preferences",
    "pref": "preferences",
    "likes": "preferences",
    "routine": "routine",
    "routines": "routine",
    "habits": "routine",
    "habit": "routine",
    "schedule": "routine",
    "general": "general",
    "other": "general",
    "misc": "general",
    "miscellaneous": "general",
}


def _now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def normalize_category(value):
    """Turn variants like 'Short-Term' or 'prefs' into a standard key."""
    if value is None:
        return None
    # re.sub replaces whitespace/hyphens with "_", so "short term" matches
    # the "short_term" key used everywhere else.
    key = re.sub(r"[\s\-]+", "_", str(value).strip().strip("\"'").casefold())
    return _CATEGORY_ALIASES.get(key)


def _write_memories(memories):
    """Write memories to disk via a temp file so the JSON cannot be corrupted."""
    try:
        MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = MEMORY_FILE.with_name(MEMORY_FILE.name + ".tmp")
        tmp.write_text(
            json.dumps({"memories": memories}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        # Atomic rename: readers see either the old complete file or the new
        # complete file, never a partially written one.
        os.replace(tmp, MEMORY_FILE)
    except OSError as exc:
        print(f"Warning: could not save memories: {exc}")


def _trim_category(memories, category, max_count):
    """Keep only the newest `max_count` entries of one category."""
    max_count = max(0, int(max_count))
    indices = [i for i, m in enumerate(memories) if m.get("category") == category]
    overflow = len(indices) - max_count
    if overflow <= 0:
        return list(memories), []
    # Using a set makes the `i in drop` check O(1) instead of scanning a list.
    drop = set(indices[:overflow])
    kept = []
    removed = []
    for i, m in enumerate(memories):
        if i in drop:
            removed.append(m)
        else:
            kept.append(m)
    return kept, removed


def _trim_memories(memories):
    """Enforce per-category limits for short-term (10) and general (20).

    The list is stored oldest-first, so when a category exceeds its limit its
    oldest entries are removed and the newest ones stay. Other categories
    (personal, preferences, routine) are never trimmed here.
    Returns (kept, removed_list).
    """
    trimmed, removed_short = _trim_category(
        list(memories), "short_term", config.MAX_SHORT_TERM_MEMORIES
    )
    trimmed, removed_general = _trim_category(
        trimmed, "general", config.MAX_GENERAL_MEMORIES
    )
    return trimmed, removed_short + removed_general


def _trim_short_term(memories):
    """Keep only the newest MAX_SHORT_TERM_MEMORIES short-term entries."""
    return _trim_category(
        list(memories), "short_term", config.MAX_SHORT_TERM_MEMORIES
    )


def load_memories():
    """Read Code/memories.json into memory, migrating old formats if needed."""
    memories = []
    try:
        raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        # Current format is {"memories": [...]}; a bare list is also accepted.
        items = raw.get("memories", []) if isinstance(raw, dict) else raw
        if isinstance(items, list):
            for item in items:
                # Older versions stored plain strings. Convert those to the
                # current dictionary format instead of crashing.
                if isinstance(item, str):
                    text, created, category = item, None, None
                    perspective = None
                elif isinstance(item, dict):
                    text = str(item.get("text", ""))
                    created = item.get("created")
                    category = normalize_category(item.get("category"))
                    perspective = item.get("perspective")
                else:
                    continue
                text = " ".join(text.split()).strip()[: config.MEMORY_MAX_CHARS]
                if text:
                    if perspective != "nova":
                        category = resolve_memory_category(text, category)
                        text = normalize_memory_perspective(text)
                    else:
                        category = category or guess_memory_category(text)
                    memories.append(
                        {
                            "text": text,
                            "category": category,
                            "created": str(created) if created else _now_iso(),
                            "perspective": "nova",
                        }
                    )
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        print(f"Warning: could not read memories from {MEMORY_FILE}")
    memories, removed = _trim_memories(memories)
    with _lock:
        _memories[:] = memories[-config.MAX_MEMORIES:]
    for old in removed:
        label = "Short-term" if old.get("category") == "short_term" else old.get("category", "Memory").title()
        print(f"{label} memory limit reached, expired: {old['text']}")
    return len(_memories)


def list_memories():
    with _lock:
        return [
            {key: value for key, value in memory.items() if key != "perspective"}
            for memory in _memories
        ]


def categories_payload():
    return [
        {"key": key, "label": config.MEMORY_CATEGORY_LABELS[key]}
        for key in config.MEMORY_CATEGORIES
    ]


def add_memory(text, category=None, perspective="user"):
    """Add one memory, skip duplicates, and enforce per-category limits.

    Short-term keeps the newest 10; general keeps the newest 20 (oldest of
    that category is dropped when the limit is exceeded).
    """
    # Collapse extra whitespace so "hi   nova" and "hi nova" count as the same.
    text = " ".join(str(text).split()).strip().strip("\"'").strip()
    if not text:
        return False
    text = text[: config.MEMORY_MAX_CHARS].rstrip()
    # Classify the original wording before converting it into Nova's POV.
    category = normalize_category(category) or guess_memory_category(text)
    if perspective != "nova":
        text = normalize_memory_perspective(text)
    key = text.casefold()  # case-insensitive duplicate check
    removed = []
    with _lock:
        if any(m["text"].casefold() == key for m in _memories):
            return False
        _memories.append(
            {
                "text": text,
                "category": category,
                "created": _now_iso(),
                "perspective": "nova",
            }
        )
        trimmed, removed = _trim_memories(_memories)
        _memories[:] = trimmed[-config.MAX_MEMORIES :]
        _write_memories(_memories)
    print(f"Memory saved [{category}]: {text}")
    for old in removed:
        if old.get("category") == "short_term":
            print(f"Short-term memory expired: {old['text']}")
        else:
            print(f"General memory limit ({config.MAX_GENERAL_MEMORIES}) reached, expired: {old['text']}")
    return True


def delete_memory(text):
    original = " ".join(str(text).split()).strip()
    if not original:
        return False
    key = original.casefold()
    with _lock:
        if not any(m["text"].casefold() == key for m in _memories):
            key = normalize_memory_perspective(original).casefold()
        before = len(_memories)
        _memories[:] = [m for m in _memories if m["text"].casefold() != key]
        changed = len(_memories) != before
        if changed:
            _write_memories(_memories)
    return changed


# re.compile() builds a reusable pattern. The leading r means "raw string", so
# backslashes are passed to the regex engine instead of being escaped by Python.
# \b marks a word boundary, so "now" matches a whole word, not "know".
_ONE_TIME_RE = re.compile(
    r"\b(today|tonight|tomorrow|right now|currently|this week|this weekend|now)\b",
    re.IGNORECASE,
)
_RECURRING_RE = re.compile(
    r"\b(every|each day|daily|weekly|monthly|usually|always|routine|schedule|habit)\b",
    re.IGNORECASE,
)


def refine_memory_category(text, category):
    """Keep one-time 'today' tasks out of the routine category."""
    if (
        category == "routine"
        and _ONE_TIME_RE.search(str(text))
        and not _RECURRING_RE.search(str(text))
    ):
        return "short_term"
    return category


_SHORT_TERM_HINT_RE = re.compile(
    r"\b(today|tonight|tomorrow|right now|currently|this week|this weekend|"
    r"remind|reminder|todo|to-do|need to|plan to|planning to|"
    r"going to|about to)\b",
    re.IGNORECASE,
)
_ROUTINE_HINT_RE = re.compile(
    r"\b(every|each day|daily|weekly|monthly|usually|routine|schedule|habit|"
    r"mornings?|evenings?|afternoons?|nights?|weekends?|mondays?|tuesdays?|"
    r"wednesdays?|thursdays?|fridays?|saturdays?|sundays?)\b",
    re.IGNORECASE,
)
_PREFERENCES_HINT_RE = re.compile(
    r"\b(?:(?:i|we)\s+(?:really\s+|also\s+|just\s+)?"
    r"(?:like|love|hate|dislike|enjoy|prefer|preference)s?\b|"
    r"(?:my|our)\s+(?:favorite|favourite)\b)",
    re.IGNORECASE,
)
_CATEGORY_HINTS = {
    "projects": re.compile(
        r"\b(?:project|prototype|build(?:ing)?|develop(?:ing|ment)?|"
        r"design(?:ing)?|coding|programming|working on|making)\b",
        re.IGNORECASE,
    ),
    "work": re.compile(
        r"\b(?:my job|my career|my employer|my boss|my coworker|my colleague|"
        r"i work(?:s|ed)? (?:at|as|for|in)|i'?m a (?:nurse|doctor|teacher|"
        r"engineer|developer|programmer|coder|manager|lawyer|chef|mechanic|"
        r"technician|scientist|writer|accountant|electrician|welder|pilot|"
        r"driver|veterinarian|dentist|pharmacist|therapist|firefighter|"
        r"officer|soldier|freelancer|entrepreneur))\b",
        re.IGNORECASE,
    ),
    "education": re.compile(
        r"\b(?:school|college|university|stud(?:y|ying|ied)|degree|class|"
        r"course|student|graduat(?:e|ed|ing)|major(?:ing)? in)\b",
        re.IGNORECASE,
    ),
    "family": re.compile(
        r"\b(?:family|wife|husband|spouse|son|daughter|kids?|children|"
        r"brothers?|sisters?|siblings?|mom|moms|mother|dad|dads|father|"
        r"parents?|grandparents?|grandma|grandpa|cousins?|aunt|uncle)\b",
        re.IGNORECASE,
    ),
    "relationships": re.compile(
        r"\b(?:friends?|partner|girlfriend|boyfriend|fiancee?|dating|"
        r"married|engaged|relationship)\b",
        re.IGNORECASE,
    ),
    "pets": re.compile(
        r"\b(?:dogs?|cats?|pets?|pupp(?:y|ies)|kittens?|birds?|fish|"
        r"hamsters?|rabbits?|reptiles?)\b",
        re.IGNORECASE,
    ),
    "health": re.compile(
        r"\b(?:health|allerg(?:y|ies|ic)|medications?|medicine|diagnos(?:is|ed)|"
        r"disabilit(?:y|ies)|condition|therapy|therapist|medical)\b",
        re.IGNORECASE,
    ),
    "location": re.compile(
        r"\b(?:live[sd]? in|i'?m from|i am from|moved to|based in|born in|"
        r"hometown|city|town|state|country|neighborhood)\b",
        re.IGNORECASE,
    ),
    "hobbies": re.compile(
        r"\b(?:hobbies|hobby|pastime|pastimes|gaming|video games|"
        r"reading|fishing|hiking|cooking|gardening|photography|"
        r"playing music|playing guitar|sports|skateboarding|painting)\b",
        re.IGNORECASE,
    ),
    "goals": re.compile(
        r"\b(?:goal|goals|dream|dreams|aspiration|aspirations|"
        r"aim(?:ing)? to|hope to|want to become|working toward|"
        r"trying to become)\b",
        re.IGNORECASE,
    ),
    "skills": re.compile(
        r"\b(?:skill|skills|good at|know how to|experienced in|"
        r"experience with|fluent in|certified in|expert at|"
        r"learning to)\b",
        re.IGNORECASE,
    ),
    "technology": re.compile(
        r"\b(?:technology|tech|software|programming language|"
        r"artificial intelligence|machine learning|python|javascript|"
        r"arduino|ollama|windows|linux|android|ios)\b",
        re.IGNORECASE,
    ),
    "devices": re.compile(
        r"\b(?:laptop|computer|desktop|pc|phone|smartphone|tablet|"
        r"console| xbox|playstation|switch|gpu|graphics card|"
        r"microphone|webcam|printer)\b",
        re.IGNORECASE,
    ),
    "possessions": re.compile(
        r"\b(?:i own|i bought|i have a|my (?:car|truck|bike|bicycle|"
        r"house|home|apartment|tool|tools|collection|camera|"
        r"console|computer|laptop|phone))\b",
        re.IGNORECASE,
    ),
    "important_dates": re.compile(
        r"\b(?:birthday|anniversary|holiday|important date|"
        r"born on|graduation date|due date)\b",
        re.IGNORECASE,
    ),
}
_PERSONAL_HINT_RE = re.compile(
    r"\b(?:my name is|i'?m named|i am named|i'?m called|i am called|"
    r"my age is|i am \d+|i'?m \d+|years old|my pronouns are)\b",
    re.IGNORECASE,
)


_GREETING_ONLY_RE = re.compile(
    r"^\s*(?:hi|hello|hey|howdy|yo|good morning|good afternoon|good evening|"
    r"good night|bye|goodbye|thanks|thank you|thx|cheers)\b",
    re.IGNORECASE,
)


def guess_memory_category(text):
    """Keyword fallback used when the decision model cannot be reached.

    Order matters: short-term patterns are checked before routine/preferences
    so phrases like "today I feel like..." land in short_term.
    """
    # Search lowercase text so "Today" and "today" behave the same.
    lower = str(text).casefold()
    if _GREETING_ONLY_RE.match(lower):
        return "short_term"
    if _SHORT_TERM_HINT_RE.search(lower):
        return "short_term"
    if _ROUTINE_HINT_RE.search(lower):
        return "routine"
    if _CATEGORY_HINTS["hobbies"].search(lower):
        return "hobbies"
    if _PREFERENCES_HINT_RE.search(lower) or any(
        word == "faviort"
        or _fuzzy_close(word, "favorite")
        or _fuzzy_close(word, "favourite")
        for word in _WORD_RE.findall(lower)
    ):
        return "preferences"
    for category, pattern in _CATEGORY_HINTS.items():
        if pattern.search(lower):
            return category
    if _PERSONAL_HINT_RE.search(lower):
        return "personal"
    return config.DEFAULT_MEMORY_CATEGORY


_CATEGORY_SIGNAL_RES = {
    "short_term": _SHORT_TERM_HINT_RE,
    "preferences": _PREFERENCES_HINT_RE,
    "routine": _ROUTINE_HINT_RE,
    **_CATEGORY_HINTS,
    "personal": _PERSONAL_HINT_RE,
}


def resolve_memory_category(text, model_category=None):
    """Use strong keyword signals first, then the model's category.

    Keywords come first because they are instant and predictable. The model's
    answer is only trusted when the text has some lexical evidence for that
    category; otherwise it falls back to general. This stops the small model
    from dumping ambiguous memories into "personal".
    """
    guessed = guess_memory_category(text)
    if guessed != config.DEFAULT_MEMORY_CATEGORY:
        return refine_memory_category(text, guessed)
    category = normalize_category(model_category)
    if category == config.DEFAULT_MEMORY_CATEGORY:
        return category
    signal_re = _CATEGORY_SIGNAL_RES.get(category)
    if signal_re is not None and not signal_re.search(str(text)):
        return config.DEFAULT_MEMORY_CATEGORY
    if signal_re is None:
        return config.DEFAULT_MEMORY_CATEGORY
    return refine_memory_category(text, category)


def heuristic_memory_category(text):
    """Return a category when a message clearly contains a saveable fact."""
    if not str(text).strip() or str(text).rstrip().endswith("?"):
        return None
    category = guess_memory_category(text)
    return category if category != config.DEFAULT_MEMORY_CATEGORY else None


# Simple keyword matching for memory injection. Stopwords are common words
# like "the", "and", "please" that would make every message match every memory.
_WORD_RE = re.compile(r"[a-z0-9']+")
_STOPWORDS = frozenset(
    """
    a about after again all also am an and any are as at be because been before
    being but by can could did do does doing don't dont for from get got had has
    have having he her here hers him his how i if in into is it its just know
    me more most my no nor not now of off on once only or other our out over
    own please really recall memories memory remember same she should so some
    such tell than that the their them then there these they thing things stuff
    this those through to too under until up very was we were what when where
    which while who whom why will with would yes you your yours
    """.split()
)
# Note: "like" was removed from stopwords so preference memories ("I like tea")
# can match preference questions ("what do I like?").

# Small synonym groups so related words pull the same memories (for example a
# memory saying "laptop" can be recalled by asking about "my computer").
_SYNONYM_GROUPS = (
    ("computer", "pc", "laptop", "machine", "desktop"),
    ("microphone", "mic", "voice", "audio"),
    ("speak", "talk", "say", "voice"),
    ("photo", "picture", "image", "snapshot"),
    ("camera", "webcam", "photo", "picture"),
    ("code", "coding", "program", "script", "python"),
    ("project", "build", "making"),
    ("name", "called", "named"),
    ("favorite", "favourite", "prefer", "preference"),
    ("like", "love", "enjoy", "prefer"),
    ("job", "work", "career"),
    ("friend", "buddy", "pal"),
)


def _stem(word):
    """Light plural/verb normalizer applied the same way to queries and memories."""
    w = word
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    # "running" -> "runn" -> "run", "stopped" -> "stopp" -> "stop".
    if len(w) > 2 and w[-1] == w[-2] and w[-1] not in "lsz":
        w = w[:-1]
    return w


def _keywords(text):
    """Turn text into a set of normalized lowercase words for matching."""
    words = set()
    for raw in _WORD_RE.findall(str(text).lower()):
        word = _stem(raw.replace("'s", "").strip("'"))
        if len(word) < 3 or word in _STOPWORDS:
            continue
        words.add(word)
    return words


def _synonyms_for(word):
    """Return the set of related words (including `word`) from synonym groups."""
    out = {word}
    for group in _SYNONYM_GROUPS:
        if word in group:
            for member in group:
                out.add(_stem(member))
    return out


def _edit_distance_within(a, b, max_dist):
    """True if Levenshtein edit distance between a and b is <= max_dist."""
    if abs(len(a) - len(b)) > max_dist:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        row_min = cur[0]
        for j, cb in enumerate(b, 1):
            val = min(
                prev[j] + 1,
                cur[j - 1] + 1,
                prev[j - 1] + (0 if ca == cb else 1),
            )
            cur[j] = val
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return False
        prev = cur
    return prev[-1] <= max_dist


def _fuzzy_close(a, b):
    """Tolerate small typos like 'qwicc'/'qwiic' or 'conectors'/'connectors'."""
    if len(a) < 4 or len(b) < 4 or a[0] != b[0]:
        return False
    max_dist = 1 if max(len(a), len(b)) <= 6 else 2
    return _edit_distance_within(a, b, max_dist)


_RECALL_QUERY_RE = re.compile(
    r"\b(?:remember|remeber|recall|memories|memory|forgot|"
    r"what do you know about|what did i (?:tell|say)|did i (?:tell|say)|"
    r"do you know (?:my|what|who)|what you (?:know|remember))\b",
    re.IGNORECASE,
)


def is_recall_query(text):
    """Return True when the user is explicitly asking Nova to recall memories."""
    return bool(_RECALL_QUERY_RE.search(str(text or "")))


def _is_noise_memory(text):
    """Skip stored non-facts (bare greetings, 'lol'/'exactly', commands)."""
    s = str(text or "").strip()
    if not s:
        return True
    if _SOCIAL_WORD_RE.match(s):
        return True
    if _GREETING_ONLY_RE.match(s) and len(s.split()) <= 3:
        return True
    if _COMMAND_START_RE.match(s):
        return True
    return False


_CATEGORY_TIE_PRIORITY = {
    "personal": 3,
    "preferences": 3,
    "routine": 2,
    "general": 1,
    "short_term": 0,
}


def _score_memory(text, query_words):
    """Score how well one memory matches the query's topic words.

    Exact/stem match = 3 points, fuzzy typo match (5+ letters) or synonym = 2,
    short fuzzy match = 1. Each query word counts at most once.
    """
    mem_words = _keywords(text)
    if not mem_words or not query_words:
        return 0
    total = 0
    for qw in query_words:
        if qw in mem_words:
            total += 3
            continue
        if any(_fuzzy_close(qw, mw) for mw in mem_words):
            total += 2 if len(qw) >= 5 else 1
            continue
        syn = _synonyms_for(qw)
        if syn & mem_words:
            total += 2
    return total


def relevant_memories(
    query_text, limit=config.MAX_INJECTED_MEMORIES, include_recent=True
):
    """Pull memories relevant to `query_text` for Nova's chat context.

    Matching handles typos (fuzzy word match), related words (synonyms), and
    explicit recall questions ("what do you remember about..."). When a normal
    message has few keyword matches and `include_recent=True`, up to 3 recent
    general/lasting memories are included as gentle background context.
    Pass `include_recent=False` for pure search (`find_memories`).
    """
    limit = max(0, int(limit))
    if limit == 0:
        return []
    query_words = _keywords(query_text)
    recall_intent = is_recall_query(query_text)
    with _lock:
        memories = [dict(m) for m in _memories]

    scored = []
    for m in memories:
        if _is_noise_memory(m["text"]):
            continue
        category = m.get("category") or config.DEFAULT_MEMORY_CATEGORY
        raw_score = _score_memory(m["text"], query_words)
        # Normal chat wants at least one solid/fuzzy/synonym match (score >= 2)
        # so random short-letter coincidences don't pull unrelated memories.
        # Explicit recall questions accept even a light single match.
        score = raw_score if (raw_score >= 2 or (recall_intent and raw_score >= 1)) else 0
        if score <= 0:
            continue
        cat_prio = _CATEGORY_TIE_PRIORITY.get(category, 1)
        if recall_intent and category != "short_term":
            cat_prio += 3
        scored.append(
            (score, cat_prio, str(m.get("created") or ""), m["text"], category)
        )
    scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    results = [
        {"text": text, "category": category}
        for _, _, _, text, category in scored[:limit]
    ]

    if include_recent and len(results) < limit:
        # In normal chat top up to a small floor (3); for explicit recall
        # questions fill all slots so Nova always has real memories to answer from.
        target = limit if recall_intent else min(3, limit)
        chosen = {r["text"].casefold() for r in results}
        for preferred_cat in (
            "general",
            "personal",
            "preferences",
            "routine",
            "short_term",
        ):
            for m in reversed(memories):
                if len(results) >= target:
                    break
                cat = m.get("category") or config.DEFAULT_MEMORY_CATEGORY
                if cat != preferred_cat or _is_noise_memory(m["text"]):
                    continue
                if m["text"].casefold() in chosen:
                    continue
                results.append({"text": m["text"], "category": cat})
                chosen.add(m["text"].casefold())
            if len(results) >= target:
                break
    return results


# Matches explicit requests like "remember my name is Tyler" or
# "don't forget that I like tea". Common misspellings are included on purpose.
_REMEMBER_RE = re.compile(
    r"\b(?:please\s+)?(?:"
    r"(?:remember|remeber|rember|remembr|rememeber)(?:\s+that)?|"
    r"(?:don'?t|do\s+not)\s+forget(?:\s+that)?"
    r")\b[:,]?\s+(.+)",
    re.IGNORECASE,
)
# These words before "remember" usually mean the sentence is a question or
# general comment ("do you remember ...") rather than a save command.
_REMEMBER_GUARD_WORDS = frozenset(
    {
        "i", "you", "we", "they", "he", "she", "it", "to", "not", "can", "could",
        "would", "will", "did", "do", "does", "ever", "still", "already", "just",
        "who", "that", "which",
    }
)


def extract_remember_fact(text):
    """Return a fact from an explicit 'remember ...' instruction, if any."""
    # Questions are not save commands ("do you remember my name?").
    if str(text).rstrip().endswith("?"):
        return None
    # match.group(1) is the captured text inside the regex's last parentheses.
    match = _REMEMBER_RE.search(str(text))
    if not match:
        return None
    # Look at the word just before "remember". "Can you remember..." is a
    # question/request, not an instruction to store a fact, so skip it.
    before = str(text)[: match.start()].strip().lower()
    if before:
        last_word = before.split()[-1].strip(",!:;.")
        if last_word in _REMEMBER_GUARD_WORDS:
            return None
    fact = match.group(1).strip().strip("\"'").strip()
    return fact or None


# Instructions sent to the small decision model when a message is ambiguous.
# Keeping the prompt here makes the model's job easier to read and edit.
DECISION_SYSTEM_PROMPT = (
    "Decide if the user's latest message contains a lasting fact about the "
    "user worth remembering.\n"
    "Reply with JSON only: {\"save\": true/false, \"category\": "
    "\"short_term|personal|preferences|routine|projects|work|education|"
    "family|relationships|pets|health|location|hobbies|goals|skills|"
    "technology|devices|possessions|important_dates|general\"}.\n"
    "save=true only for lasting user facts such as preferences, routines, "
    "projects, work, education, family, relationships, pets, health, hobbies, "
    "goals, skills, technology, or current tasks/plans. save=false for questions, "
    "commands, greetings, thanks, compliments, insults, or small talk.\n"
    "Choose the narrowest matching category. Categories: short_term=temporary "
    "task or near-term plan; personal=name, age, or identity; "
    "preferences=likes, dislikes, favorites (including misspellings); "
    "routine=recurring habits; projects=things being built or developed; "
    "work=job or career; education=school or learning; family=relatives; "
    "relationships=friends or partners; pets=animals owned; health=medical "
    "facts; location=where the user lives or is from; hobbies=leisure "
    "activities; goals=long-term aims; skills=abilities; technology=software "
    "or technical interests; devices=computers, phones, and hardware; "
    "possessions=other owned items; important_dates=birthdays and anniversaries; "
    "general=lasting fact that truly fits none of these.\n"
    "A misspelled word such as 'faverit' or 'faviort' still means favorite "
    "and belongs in preferences.\n"
    "When unsure, use save=false."
)

CATEGORY_SYSTEM_PROMPT = (
    "Classify the memory into exactly one category. Choose the narrowest fit; "
    "do not use general when a category below fits.\n"
    "short_term=temporary task or near-term plan; personal=name, age, identity; "
    "preferences=likes, dislikes, favorites; routine=recurring habits; "
    "projects=things being built or developed; work=job or career; "
    "education=school or learning; family=relatives; relationships=friends or "
    "partners; pets=animals; health=medical facts; location=where someone "
    "lives or is from; hobbies=leisure activities; goals=long-term aims; "
    "skills=abilities; technology=software or technical interests; "
    "devices=computers, phones, and hardware; possessions=other owned items; "
    "important_dates=birthdays and anniversaries; general=lasting facts that "
    "truly fit none of these.\n"
    "Spelling errors do not change meaning: 'faverit' and 'faviort' mean "
    "favorite and belong in preferences.\n"
    "Reply with JSON only: {\"category\": \"...\"}\n"
    "Examples:\n"
    "\"my dog is named Max\" -> {\"category\": \"pets\"}\n"
    "\"i like pizza\" -> {\"category\": \"preferences\"}\n"
    "\"i go to the gym every morning\" -> {\"category\": \"routine\"}\n"
    "\"my faverit color is blue\" -> {\"category\": \"preferences\"}\n"
    "\"i am building a robot\" -> {\"category\": \"projects\"}\n"
    "\"petg is strong plastic\" -> {\"category\": \"general\"}"
)

# Messages that are only short acknowledgements; they are not worth saving.
_SOCIAL_ONLY_RE = re.compile(
    r"^\s*(?:ok|okay|cool|nice|great|awesome)\b",
    re.IGNORECASE,
)
_QUESTION_START_RE = re.compile(
    r"^\s*(what|who|where|when|why|how|which|do|does|did|is|are|was|were|"
    r"can|could|would|should|will|have|has)\b",
    re.IGNORECASE,
)
# Direct requests to Nova (for example "write a poem...") are commands, not
# facts about the user, so they should never become memories.
_COMMAND_START_RE = re.compile(
    r"^\s*(?:please\s+)?(?:write|tell|draw|make|create|show|give|explain|sing|"
    r"generate|play|open|list|say|describe|compare|translate|summarize|summarise|"
    r"count|solve|calculate|compute|help|find|search|recommend|suggest|compose|"
    r"code|build|design|invent)\b",
    re.IGNORECASE,
)
# Short pure reactions ("that was really good", "exactly", "lol") are not
# lasting facts worth remembering.
_REACTION_PHRASE_RE = re.compile(
    r"^\s*(?:(?:that(?:'s| was| is)?|this was|it was)\s+)?"
    r"(?:(?:really|relly|very|so|super|pretty|absolutely)\s+)?"
    r"(?:good|great|cool|awesome|amazing|nice|funny|perfect|hilarious|"
    r"interesting|helpful|trash|terrible|awful|bad|dumb|stupid)"
    r"\s*[.!]*\s*$",
    re.IGNORECASE,
)
_SOCIAL_WORD_RE = re.compile(
    r"^\s*(?:exactly|lol|lmao|haha+|hahaha+|wow|whoa|yay|yes|yeah|yep|no|nope|"
    r"sure|ok|okay|got it|makes sense|sounds good|good to know)\s*[.!]*\s*$",
    re.IGNORECASE,
)
_SCORE_ONLY_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*/\s*\d+\s*[.!]*\s*$")
_REQUEST_PHRASE_RE = re.compile(
    r"\b(?:tell me|show me|write (?:me|a|an)|draw (?:me|a|an)|make (?:me|a|an)|"
    r"explain|what happens if|what would happen|can you|could you|would you)\b",
    re.IGNORECASE,
)
_ASSISTANT_TARGET_RE = re.compile(
    r"\bi\s+(?:really\s+|so\s+much\s+)?(?:love|like|adore|hate)\s+(?:you|u|ya)\b",
    re.IGNORECASE,
)
_REACTION_ONLY_RE = re.compile(
    r"^\s*(?:i\s+)?(?:really\s+)?(?:love|like|hate|adore)\s+(?:it|that|this)"
    r"\s*[.!]*\s*$",
    re.IGNORECASE,
)


def clean_memory_text(text):
    text = " ".join(str(text).split()).strip().strip("\"'").strip()
    return text[: config.MEMORY_MAX_CHARS].rstrip()


def _match_case(match, replacement):
    if match.group(0)[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def _third_person_verb(verb):
    lower = verb.casefold()
    irregular = {"am": "is", "are": "is", "have": "has", "do": "does", "go": "goes"}
    if lower in irregular:
        return irregular[lower]
    if lower.endswith("ed") or lower in {
        "became", "began", "bought", "brought", "built", "came", "caught",
        "chose", "did", "drank", "drove", "ate", "felt", "found", "gave",
        "got", "grew", "had", "heard", "held", "kept", "knew", "left",
        "lost", "made", "met", "read", "ran", "said", "saw", "sent",
        "slept", "spoke", "stood", "taught", "thought", "told", "took",
        "wore", "went", "won", "wrote",
    }:
        return verb
    if len(lower) > 1 and lower.endswith("y") and lower[-2] not in "aeiou":
        return verb[:-1] + ("IES" if verb.isupper() else "ies")
    if lower.endswith(("s", "x", "z", "ch", "sh", "o")):
        return verb + ("ES" if verb.isupper() else "es")
    return verb + ("S" if verb.isupper() else "s")


_NOVA_OBJECT_YOU_RE = re.compile(
    r"\b((?:love|like|hate|adore|know|see|hear|tell|ask|help|remember|"
    r"call|visit|trust|support|follow|watch|meet|give|show|send|teach|"
    r"thank|miss|need|want)(?:s|ed|d)?|with|to|for|about|of|from|at|by)\s+you\b",
    re.IGNORECASE,
)


def normalize_memory_perspective(text):
    """Write user-authored memories from Nova's point of view.

    First-person user facts become explicitly about the user; second-person
    references to Nova become first-person Nova facts.
    """
    text = clean_memory_text(text)
    replacements = (
        (r"\bI(?:'m| am)\b", "The user is"),
        (r"\bI(?:'ve| have)\b", "The user has"),
        (r"\bI(?:'ll| will)\b", "The user will"),
        (r"\bI(?:'d| would)\b", "The user would"),
        (r"\bI do\b", "The user does"),
        (r"\bI don't\b", "The user doesn't"),
        (r"\bI can't\b", "The user can't"),
        (r"\bI won't\b", "The user won't"),
        (r"\bI didn't\b", "The user didn't"),
        (r"\bI was\b", "The user was"),
        (r"\bI can\b", "The user can"),
        (r"\bI should\b", "The user should"),
        (r"\bI could\b", "The user could"),
        (r"\bI\s+([a-z]+)\b", None),
        (r"\bI\b", "The user"),
        (r"\bmyself\b", "themself"),
        (r"\bmine\b", "the user's"),
        (r"\bmy\b", "the user's"),
        (r"\bme\b", "the user"),
        (r"\b(?:you are|you're)\b", "I am"),
        (r"\b(?:you've|you have)\b", "I have"),
        (r"\byou will\b|\byou'll\b", "I will"),
        (r"\byou would\b|\byou'd\b", "I would"),
        (r"\byou do\b", "I do"),
        (r"\byou don't\b", "I don't"),
        (r"\byou can\b", "I can"),
        (r"\byou should\b", "I should"),
        (r"\byou could\b", "I could"),
        (r"\byou were\b", "I was"),
        (r"\byourself\b", "myself"),
        (r"\byours\b", "mine"),
        (r"\byour\b", "my"),
    )
    for pattern, replacement in replacements:
        compiled = re.compile(pattern, re.IGNORECASE)
        if replacement is None:
            text = compiled.sub(
                lambda match: _match_case(
                    match,
                    "The user " + _third_person_verb(match.group(1)),
                ),
                text,
            )
        else:
            text = compiled.sub(
                lambda match, value=replacement: _match_case(match, value),
                text,
            )

    text = _NOVA_OBJECT_YOU_RE.sub(
        lambda match: f"{match.group(1)} me", text
    )
    text = re.sub(r"\byou\b", "I", text, flags=re.IGNORECASE)
    return text[: config.MEMORY_MAX_CHARS].rstrip()


def _is_skippable_message(text):
    """Return True when a message clearly should not become a memory."""
    stripped = str(text).strip()
    if not stripped or stripped.endswith("?"):
        return True
    if _QUESTION_START_RE.match(stripped) or _COMMAND_START_RE.match(stripped):
        return True
    if _SOCIAL_ONLY_RE.match(stripped):
        return True
    if _REACTION_PHRASE_RE.match(stripped) or _SOCIAL_WORD_RE.match(stripped):
        return True
    if _SCORE_ONLY_RE.match(stripped) or _REQUEST_PHRASE_RE.search(stripped):
        return True
    if _ASSISTANT_TARGET_RE.search(stripped) or _REACTION_ONLY_RE.match(stripped):
        return True
    if mood.heuristic_mood_delta(stripped) < 0:
        return True
    return False


def heuristic_decision(text):
    """Fast deterministic memory decision for clear cases.

    Returns a decision dict, or None when the decision model should classify
    an ambiguous message. Doing clear cases with rules is instant and avoids
    waiting for the small model.
    """
    # 1. Explicit "remember ..." always saves the requested fact.
    explicit = extract_remember_fact(text)
    if explicit:
        fact = clean_memory_text(explicit)
        if fact:
            return {
                "save": True,
                "text": fact,
                "category": resolve_memory_category(fact),
            }
    # 2. Questions, greetings-only reactions, insults, etc. are skipped.
    if _is_skippable_message(text):
        return {
            "save": False,
            "text": "",
            "category": config.DEFAULT_MEMORY_CATEGORY,
        }
    # 3. Keyword categories (personal, preferences, routine, short-term) save
    #    the user's own wording, so the model cannot invent extra details.
    category = guess_memory_category(text)
    if category != config.DEFAULT_MEMORY_CATEGORY:
        fact = clean_memory_text(text)
        if fact:
            return {
                "save": True,
                "text": fact,
                "category": refine_memory_category(fact, category),
            }
    # 4. Unknown/ambiguous message: let the decision model decide.
    return None


def decide_memory(text, recent_messages=None):
    """Classify whether text should be saved as a memory.

    Clear cases are handled deterministically; only ambiguous messages go to
    the small decision model.
    """
    heuristic = heuristic_decision(text)
    if heuristic is not None:
        return heuristic

    # Build a short context snippet so the small model knows what the user
    # was talking about. Keeping it short makes the decision fast.
    context_lines = []
    for message in (recent_messages or [])[-4:]:
        content = " ".join(str(message.get("content", "")).split())[:300]
        if not content:
            continue
        speaker = "User" if message.get("role") == "user" else "Nova"
        context_lines.append(f"{speaker}: {content}")
    prompt = ""
    if context_lines:
        prompt += "Recent conversation:\n" + "\n".join(context_lines) + "\n\n"
    prompt += f"Latest user message:\n{str(text).strip()[:1000]}"

    data = ollama.ask_json_model(DECISION_SYSTEM_PROMPT, prompt)
    if data is None:
        # Model unavailable or returned bad JSON; skip saving this turn.
        return None

    save_raw = data.get("save")
    # Models sometimes return the string "true" instead of real boolean true.
    if isinstance(save_raw, str):
        save = save_raw.strip().casefold() in {"true", "yes", "1", "save"}
    else:
        save = bool(save_raw)
    # Final safety net: never save questions/insults even if the model says yes.
    if _is_skippable_message(text):
        save = False
    memory = clean_memory_text(text) if save else ""
    if save and memory:
        category = resolve_memory_category(memory, data.get("category"))
    else:
        save = False
        category = config.DEFAULT_MEMORY_CATEGORY
    return {
        "save": save,
        "text": memory,
        "category": category,
    }


def classify_memory_category(text):
    """Pick a category, using keywords first and the decision model only for
    ambiguous memories."""
    guessed = guess_memory_category(text)
    # A non-default guess means a keyword gave us a confident answer.
    if guessed != config.DEFAULT_MEMORY_CATEGORY:
        return refine_memory_category(text, guessed)
    data = ollama.ask_json_model(
        CATEGORY_SYSTEM_PROMPT,
        f"Memory: {str(text).strip()[:1000]}",
    )
    if data:
        category = normalize_category(
            data.get("category") or data.get("memory_category")
        )
        return resolve_memory_category(text, category)
    return config.DEFAULT_MEMORY_CATEGORY


def save_heuristic_memory(user_text):
    """Save a clear explicit/preference/routine fact immediately."""
    decision = heuristic_decision(user_text)
    if decision and decision["save"] and decision["text"]:
        return add_memory(decision["text"], decision["category"])
    return False


def _is_valid_tagged_fact(fact):
    """Model [REMEMBER: ...] tags sometimes contain reactions or commands."""
    cleaned = clean_memory_text(fact)
    if not cleaned or len(cleaned.split()) < 2:
        return False
    return not _is_skippable_message(cleaned)


def process_turn_memories(user_text, recent_messages, tagged_facts=()):
    """Auto-classify memories from one completed chat turn."""
    try:
        decision = decide_memory(user_text, recent_messages)
        if decision and decision["save"] and decision["text"]:
            add_memory(decision["text"], decision["category"])

        # Nova can also emit hidden [REMEMBER: ...] facts in its reply. Save
        # those too, but skip a duplicate of what the user message already saved
        # and skip junk tags like [REMEMBER: exactly] or commands.
        for fact in tagged_facts:
            if not _is_valid_tagged_fact(fact):
                continue
            if (
                decision
                and decision["save"]
                and decision["text"].casefold() == fact.casefold()
            ):
                continue
            add_memory(
                clean_memory_text(fact),
                classify_memory_category(fact),
                perspective="nova",
            )
    except Exception as exc:
        # Memory errors should never crash the chat request.
        print(f"Warning: memory processing failed: {exc}")


_REMEMBER_TAG_RE = re.compile(r"\[REMEMBER:\s*(.*?)\]", re.IGNORECASE | re.DOTALL)
_REMEMBER_TAG_PREFIX = "[REMEMBER:"


def filter_reply_chunk(buffer, delta="", flush=False, on_fact=None):
    """Strip [REMEMBER: ...] tags from streamed text and collect their facts.

    Text arrives in small pieces, so a tag can be split across chunks
    ("[REMEM" then "BER: dogs]"). `buffer` keeps the unfinished tail until the
    next piece arrives.

    Returns (pending_buffer, safe_text_to_emit).
    """
    buffer += delta
    # Remove every complete [REMEMBER: ...] tag that is now in the buffer.
    while True:
        match = _REMEMBER_TAG_RE.search(buffer)
        if not match:
            break
        # group(1) with .*? captures the text inside the brackets.
        fact = match.group(1).strip()
        if fact and _is_valid_tagged_fact(fact):
            if on_fact is not None:
                # Caller (backend) collects the fact for later processing.
                on_fact(fact)
            else:
                add_memory(
                    clean_memory_text(fact),
                    classify_memory_category(fact),
                    perspective="nova",
                )
        # Cut the tag out of the text shown to the user.
        buffer = buffer[: match.start()] + buffer[match.end() :]

    if flush:
        # End of stream: discard a broken, never-closed tag instead of showing it.
        idx = buffer.upper().rfind(_REMEMBER_TAG_PREFIX)
        if idx != -1 and "]" not in buffer[idx:]:
            buffer = buffer[:idx]
        return "", buffer

    # Hold back a trailing "[" or partial tag because it might finish in the
    # next chunk. rfind returns the last occurrence, or -1 if not found.
    idx = buffer.rfind("[")
    if idx != -1:
        tail = buffer[idx:].upper()
        if tail.startswith(_REMEMBER_TAG_PREFIX) or _REMEMBER_TAG_PREFIX.startswith(tail):
            return buffer[idx:], buffer[:idx]
    return "", buffer
