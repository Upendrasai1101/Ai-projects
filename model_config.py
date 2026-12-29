"""Model routing, project identity and strict response contracts. No credentials or app imports."""
import re

GROQ_CHAT_MODEL = "openai/gpt-oss-20b"
GROQ_MEMORY_MODEL = GROQ_CHAT_MODEL
GROQ_REASONING_MODEL = "openai/gpt-oss-120b"
GROQ_VISION_MODEL = "qwen/qwen3.8-27b"
GROQ_AUDIO_MODEL = "whisper-large-v3-turbo"
OPENROUTER_FALLBACK_MODEL = "openrouter/free"


def _object(**properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def _strict(name, schema):
    return {"type": "json_schema",
            "json_schema": {"name": name, "strict": True, "schema": schema}}


COMPARISON_FORMAT = _strict("comparison", _object(
    rows={"type": "array", "items": _object(
        label={"type": "string"}, value={"type": "number"}, unit={"type": "string"})},
    note={"type": "string"},
))
CHART_FORMAT = _strict("chart", _object(
    chart_type={"type": "string", "enum": ["bar", "line", "pie"]},
    title={"type": "string"},
    labels={"type": "array", "items": {"type": "string"}},
    datasets={"type": "array", "items": _object(
        label={"type": "string"}, data={"type": "array", "items": {"type": "number"}})},
))
MAP_FORMAT = _strict("location", _object(
    lat={"type": "number"}, lon={"type": "number"}, zoom={"type": "integer"},
    label={"type": "string"}, description={"type": "string"},
))
MEMORY_FIELDS = ("name", "role", "skills", "location", "college", "company", "job_target")
MEMORY_FORMAT = _strict("profile", _object(**{
    field: {"type": ["string", "null"]} for field in MEMORY_FIELDS
}))


# Project-owned facts supplied by the developer. Never use live search to invent attribution.
PROJECT_IDENTITY_EN = (
    "I am Panda AI V9, a portfolio AI assistant developed by Upendra Sai Chaturvedula. "
    "The original creation was assisted by Claude Code. The later maintenance, security improvements, "
    "UI redesign, testing and final implementation were completed by Upendra Sai with assistance from Codex and ChatGPT. "
    "Panda AI is built with Python, Flask, HTML, CSS and JavaScript and integrates third-party AI models; "
    "it is not a foundation model trained from scratch."
)
PROJECT_IDENTITY_ROMAN_TE = (
    "Nenu Panda AI V9. Ee project ni Upendra Sai Chaturvedula develop chesaru. "
    "Original creation time lo Claude Code assistance use chesaru. Tarvata maintenance, security improvements, "
    "UI redesign, testing and final implementation lo Codex and ChatGPT assistance teesukunnaru. "
    "Python, Flask, HTML, CSS, JavaScript and third-party AI models tho build chesaru; foundation model ni scratch nunchi train cheyaledu."
)
PROJECT_IDENTITY_TE = (
    "నేను Panda AI V9. ఈ ప్రాజెక్టును Upendra Sai Chaturvedula అభివృద్ధి చేశారు. "
    "ప్రారంభ నిర్మాణంలో Claude Code సహాయం, తర్వాత నిర్వహణ, భద్రతా మెరుగుదలలు, UI మార్పులు, పరీక్షలు మరియు "
    "తుది అమలులో Codex మరియు ChatGPT సహాయం ఉపయోగించారు. Python, Flask, HTML, CSS, JavaScript మరియు "
    "బాహ్య AI మోడళ్లతో నిర్మించారు; సొంత foundation model‌ను మొదటి నుంచి శిక్షణ ఇవ్వలేదు."
)

_SELF = r"(?:you|panda ai(?: v9)?)"
_IDENTITY_EN = re.compile(r"(?:"
    r"who (?:created|built|developed|made|designed|programmed|maintains|maintained|manages|develops)(?: and (?:maintains|maintained|built|developed))? " + _SELF +
    r"|who (?:is|was) (?:your|panda ai(?: v9)?'s) (?:creator|developer|maintainer|owner)"
    r"|how (?:were|are) you (?:created|built|developed|made|maintained)"
    r"|how (?:was|is) panda ai(?: v9)? (?:created|built|developed|made|maintained)"
    r"|(?:what|who) are you|(?:tell me about|introduce) yourself"
    r"|(?:who|what) is panda ai(?: v9)?"
    r"|who (?:does|did) (?:your|panda ai(?: v9)?'s) maintenance"
    r")", re.I)
_IDENTITY_ROMAN_CLAUSE = (r"(?:(?:ninnu|nuvvu|panda ai(?: v9)?|nee) )?(?:(?:evaru|everu|evvaru|ela) "
    r"(?:create|creation|develop|build|maintain|maintance|maintenance|maintanence|maintanace) "
    r"(?:chesaru|chesaaru|chestaru|chestharu|chestunnaru|chesthunnaru|chesav|chesthav))")
_IDENTITY_ROMAN = re.compile(_IDENTITY_ROMAN_CLAUSE + r"(?: (?:and )?" + _IDENTITY_ROMAN_CLAUSE + r")*",re.I)
_IDENTITY_TE = re.compile(r"(?:(?:నిన్ను|నువ్వు|పాండా ఏఐ|నీకు) )?(?:ఎవరు|ఎలా) (?:సృష్టించారు|తయారు చేశారు|రూపొందించారు|అభివృద్ధి చేశారు|నిర్వహిస్తున్నారు|నిర్వహించారు)")


def project_identity_reply(question):
    """Match only standalone project identity queries, not questions about other people/topics."""
    if not isinstance(question,str) or not question.strip(): return None
    q=' '.join(question.strip().lower().replace('’',"'").split())
    q=re.sub(r'^(?:please |hey panda[, ]+|panda ai[, ]+|bro[, ]+)','',q).strip(' ?.!')
    if _IDENTITY_EN.fullmatch(q): return PROJECT_IDENTITY_EN
    # Combined English clauses must each be about Panda AI itself.
    parts=[p.strip(' ?.!') for p in re.split(r'[,;?]+|\s+and\s+(?=(?:who|how|what)\b)',q) if p.strip(' ?.!')]
    if len(parts)>1 and all(_IDENTITY_EN.fullmatch(part) for part in parts): return PROJECT_IDENTITY_EN
    roman=re.sub(r'[,;?]+',' ',q)
    roman=' '.join(roman.split())
    if _IDENTITY_ROMAN.fullmatch(roman): return PROJECT_IDENTITY_ROMAN_TE
    if _IDENTITY_TE.fullmatch(q): return PROJECT_IDENTITY_TE
    return None
