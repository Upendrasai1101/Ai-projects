# FILE: modules/mail/mail_prompts.py
import re


_CONTACT = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?:https?://|www\.)[^\s<>]+|"
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,5}\)[ .-]?)?\d(?:[ .-]?\d){6,14}(?!\w)", re.I)


def verified_contacts(text, data):
    """Allow supplied contact details only. Keep the rest of the draft."""
    def key(raw):
        return raw.rstrip(".,").casefold() if re.search(r"[@a-z]", raw, re.I) else re.sub(r"\D", "", raw)
    allowed = {key(m[0]) for v in data.values() if isinstance(v, str) for m in _CONTACT.finditer(v)}
    def filter_contact(match):
        raw = match[0]
        if re.fullmatch(r"(?:\d{4}[-.]\d{1,2}[-.]\d{1,2}|\d{1,2}[-.]\d{1,2}[-.]\d{4})", raw):
            return raw
        return raw if key(raw) in allowed else ""
    clean = _CONTACT.sub(filter_contact, text)
    return "\n".join(line.rstrip() for line in clean.splitlines() if not re.fullmatch(
        r"\s*(?:phone|e-?mail|mobile|contact|tel|website|linkedin)?\s*[:|,./ -]+\s*", line, re.I)).strip()


def grounded_pitch(text, data):
    """Keep generated phrasing only when its vocabulary is grounded in the form."""
    def field(*names):
        return next((" ".join(data[n].split()) for n in names
                     if isinstance(data.get(n), str) and data[n].strip()), "")

    sender = field("sender_name")
    role = field("sender_role")
    skills = field("sender_skills", "skills")
    project = field("sender_project", "project_name")
    college = field("college")
    job = field("target_job", "job_target")
    recipient = field("recipient", "recipient_role")
    facts = [v for v in (sender, role, skills, project, college, job, recipient) if v]
    if not facts:
        return text
    words = lambda s: set(re.findall(r"[\w+#]+", s.casefold()))
    neutral = """subject application for position role dear hiring team manager hello hi
        i am a an the and at to with my is in of as your name applying apply interested
        opportunity would welcome discuss how can could contribute thank you for time
        consideration look forward hearing from regards sincerely best skills include
        project about more please me this opportunity learn background fit"""
    if (not words(text) - words(" ".join(facts) + " " + neutral)
            and all(v.casefold() in text.casefold() for v in facts)):
        return text
    target = job or "an opportunity with your team"
    details = [f"I am writing to apply for {target}."]
    if role:
        details.append(f"My current role is {role}.")
    if college:
        details.append(f"My college is {college}.")
    if skills:
        details.append(f"My skills include {skills}.")
    if project:
        details.append(f"My project or experience — {project}")
    return (f"Subject: Application for {target}\n\nDear {recipient or 'Hiring Team'},\n\n"
            + " ".join(details) + "\n\nI would welcome the opportunity to discuss how I could "
            "contribute to your team. Thank you for your consideration.\n\n"
            + (f"Best regards,\n{sender}" if sender else "Best regards"))


def build_pitch_prompt(data: dict) -> str:
    """
    Cold email prompt for job seekers and freelancers.
    All fields pulled from the request body dict.
    Missing fields fall back to safe defaults.
    """
    return f"""Write a professional cold email for a job application.

Sender details:
  Name         : {data.get('sender_name', '')}
  Role / Title : {data.get('sender_role', '')}
  Skills       : {data.get('sender_skills') or data.get('skills', '')}
  Key project  : {data.get('sender_project') or data.get('project_name', '')}
  College      : {data.get('college', '')}
  Target job   : {data.get('target_job') or data.get('job_target', '')}

Recipient: {data.get('recipient') or data.get('recipient_role', 'Hiring Manager')}

Rules:
- Include a Subject: line at the top
- Professional but warm tone
- Mention the key project only if supplied. Never invent qualifications, results or experience.
- Use supplied field values verbatim. Do not infer project features, tools, seniority or outcomes.
- Omit missing details. Do not add a phone number, email address, or link to the signature.
- Maximum 3 short paragraphs
- End with a clear call-to-action
- Do NOT use placeholders like [Company Name]
- No bullet points inside the email body
- Output ONLY the email text, no explanation"""


def build_draft_prompt(data: dict) -> str:
    """
    Formal draft prompt for general professional communication.
    Examples: leave applications, escalations, requests.
    """
    tone = data.get("tone", "formal")
    return f"""Write a {tone} professional email.

Details:
  Subject : {data.get('subject',     'Not specified')}
  Context : {data.get('context',     'Not specified')}
  From    : {data.get('sender_name', 'The Sender')}

Rules:
- Include Subject: line at the top
- Appropriate {tone} salutation and sign-off
- Use only supplied facts and contact details. Omit missing details without placeholders.
- Clear, concise body — no filler phrases
- Maximum 2-3 paragraphs
- Output ONLY the email text, no explanation"""
