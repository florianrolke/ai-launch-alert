"""Plain keyword rules: is this a launch, and what kind? Edit the lists to taste.

All matching ignores upper and lower case.
"""
import re

# A company's own category label that means "this is not a launch".
SKIP_CATEGORIES = {
    "research", "safety and alignment", "company", "company news", "global affairs",
    "public policy", "startup", "engineering", "publication", "b2b story", "science",
    "intelligence age", "ai adoption", "customer stories", "events",
}

# Words in a headline that mean "this is not a launch".
SKIP_HEADLINE = [
    r"^(how|why|what|inside|behind)\b",
    r"\b(hiring|careers|join us|new office|office in)\b",
    r"\b(partnership|partners with|teams up|collaborat\w*|alliance|joins|expands? (to|in))\b",
    r"\b(customer story|case study|stories|webinar|summit|conference|hackathon|contest|meetup|insiders)\b",
    r"\b(year in review|recap|highlights|of 20\d\d|in 20\d\d|tips|prompts)\b",
    r"\b(policy|policies|statement|principles|regulation|election|government|constitution)\b",
    r"\b(research|study|report|survey|lessons|we learned)\b",
    r"\b(grants?|fund|funding|scholarship|donat\w*|raises|series [a-h])\b",
    r"\b(an update on|our approach|letter from)\b",
]

# Blogs and newsrooms: a headline needs one of these to count as a launch.
LAUNCH_WORDS = [
    r"^(introducing|announcing|meet|launching|presenting|try)\b",
    r"\b(launch\w*|now available|now in|generally available|general availability|public preview|in preview)\b",
    r"\b(is|are) (here|now)\b",
    r"\b(new|adds?|upgrade\w*|rolling out|rolls out|available (in|on|today))\b",
    r"\bgets? (smarter|better|faster)\b",
]

# The company's own first lines can also say it plainly.
ANNOUNCES = r"\b(we're|we are|we’re|today,? we|google is) (also )?(announcing|introducing|launching|releasing)\b"

# In sources limited to a few lines a week, headlines like these come first.
BIG = r"^(introducing|announcing|meet)\b|\bgenerally available\b"

# Other signs in the first lines that something can be used now.
NEW_MODEL_SUMMARY = r"\bis our [^.]{0,40}\bmodel\b"
NOW_IN_PREVIEW = r"\b(enters?|now in) (experimental |public |private )?preview\b"

# The company's own first lines that show it is a program, not something to use.
SKIP_SUMMARY = r"\bis a new (program|programme|initiative|fund|team|partnership)\b"

# Changelogs from GitHub and others: keep only lines that are about AI.
AI_WORDS = r"\b(copilot|ai|a\.i\.|models?|agents?|agentic|claude|gpt|gemini|grok|mcp|llm)\b"

SHUT_DOWN = (r"\b(deprecat\w*|retir(e|ed|es|ing|ement)|sunsets?|sunsetting|shut(s|ting)? ?down|"
             r"support (for|of) .{1,60} ends?|turns? off (in|on)|discontinu\w*|end[- ]of[- ](life|support)|no longer (available|supported)|will be removed)\b")

PRICE = (r"\b(pric(e|es|ed|ing)|cheaper|discounts?|billing|per million tokens|"
         r"now free|free (for|tier|plan)|costs? (less|cut|drop))\b")

# A model name followed by a version number, for example "Claude Opus 5" or "Gemini Live 1".
# The name must not only say where a model can now be used ("Grok 4.6 on Amazon Bedrock").
MODEL_NAME = (r"\b(gpt|claude|opus|sonnet|haiku|gemini|gemma|mistral|codestral|grok|llama|muse|"
              r"lyria|veo|imagen|sora|phi|deepseek|nemotron|qwen|kimi)([ -][a-z]+){0,2}[ -]?v?\d")
ELSEWHERE = (r"\b(in|on|for|to|inside) (the )?(github|microsoft|azure|aws|amazon|google (cloud|workspace)|vertex|"
             r"databricks|gemini enterprise|copilot|foundry|slack|excel|word|powerpoint)\b")

# Google also names models without a number ("Introducing Gemini Helium"). Its own category
# "Gemini models" is needed as well, because "Introducing Gemini Notebook" is not a model.
NAME_WITHOUT_NUMBER = r"^(introducing|meet) gemini [a-z]+$"

# Words in a headline that show an item is for people who write software. Such items go into
# the short block "For developers" at the end. New models always stay in the main list.
# Whole sources can be marked too: "for": "developers" in sources.json.
DEVELOPER_WORDS = (r"\b(apis?|sdk|cli|mcp|webhooks?|embedding\w*|(open)?telemetry|self-hosted|claude code|"
                   r"claude platform|antigravity|jetbrains|vs ?code|visual studio code|github|repositor(y|ies)|"
                   r"open[- ]weights?|fine-tun\w*|foundry|message streaming|structured outputs|code review|"
                   r"pull requests?|bigquery|audit log\w*|admin console|developers?|v?\d+\.\d+\.\d+)\b")


def plain(text):
    """Lower case, with the unusual hyphens some companies use turned into '-'."""
    return re.sub(r"[\u2010-\u2015]", "-", text or "").lower()


def found(patterns, text):
    if isinstance(patterns, str):
        patterns = [patterns]
    return any(re.search(p, text) for p in patterns)


def is_launch(title, categories=(), mode="launches", ai_only=False, summary=""):
    head = plain(title)
    about = plain(summary)[:400]
    cats = {plain(c) for c in categories}
    if not head:
        return False
    if mode == "releases":
        return True
    if ai_only and not found(AI_WORDS, head + " " + " ".join(cats)):
        return False
    if found(SHUT_DOWN, head) or "retired" in cats:
        return True
    if found(SKIP_HEADLINE, head):
        return False
    if mode == "changelog":
        return True
    if mode == "changelog_launches":
        return found(LAUNCH_WORDS + [r"\bcan now\b"], head)
    # The company itself files this under releases or products: that is enough.
    if cats & {"release", "product", "product news"}:
        return True
    if cats & SKIP_CATEGORIES or found(SKIP_SUMMARY, about):
        return False
    return (found(LAUNCH_WORDS + [PRICE, MODEL_NAME], head)
            or found([ANNOUNCES, NEW_MODEL_SUMMARY, NOW_IN_PREVIEW], about))


def for_developers(title, kind, source_is_for=""):
    """True: the item belongs in the short block at the end, not in the main list."""
    if source_is_for == "developers":
        return True
    return kind != "New model" and found(DEVELOPER_WORDS, plain(title))


def is_big(title):
    """A finished product rather than a small change. Decides who stays when a source is limited."""
    return found(BIG, plain(title))


def kind_of(title, categories=(), mode="launches", summary=""):
    head = plain(title)
    if found(SHUT_DOWN, head) or "retired" in {plain(c) for c in categories}:
        return "Shut down"
    if found(PRICE, head):
        return "Price change"
    # Changelogs say what changed in a product. A new model is counted once, from the news
    # page of the company that made it, not again for every place that offers it.
    if mode != "launches":
        return "New feature or tool"
    if "gemini models" in {plain(c) for c in categories} and re.search(NAME_WITHOUT_NUMBER, head):
        return "New model"
    # "... with GPT-6" or "... for Gemini 4" is a feature that uses a model, not a new model.
    name = re.search(MODEL_NAME, head)
    if name:
        before = head[:name.start()]
        after = head[name.start():]
        used = re.search(r"\b(with|using|for|powered by)\s+(claude )?$", before)
        tweak = re.search(r"\b(limits?|support|integration|settings?|higher|improved|context window|reasoning)\b", before + after)
        if not used and not tweak and not re.search(ELSEWHERE, after):
            return "New model"
    if re.search(r"\b(introducing|announcing|meet|new)\b[^:.]*\bmodels?\b", head):
        return "New model"
    # "We're announcing Gemini Live 1" in the company's first lines.
    about = plain(summary)[:400]
    if re.search(ANNOUNCES + r"[^.]{0,20}?" + MODEL_NAME, about) or re.search(NEW_MODEL_SUMMARY, about):
        return "New model"
    return "New feature or tool"
