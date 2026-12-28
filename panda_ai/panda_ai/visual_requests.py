"""Opt-in chat visuals. No model, network or project-specific lookup tables."""
import logging
import math
import json
import re
from decimal import Decimal, ROUND_HALF_UP


def requested_visual(query, choice="auto"):
    q = " ".join(query.casefold().split())
    if choice == "text" or re.search(
            r"\b(?:no|without|skip|avoid|never|don't|don’t|do not|text only|vaddu|vaddhu)\b", q):
        return None
    if choice in ("map", "chart"):
        return choice
    if choice != "auto" or re.search(r"\b(?:how (?:do|to|can)|explain|tutorial|code for|what is a|"
                                      r"map function|map method|map in (?:python|java|javascript)|graph theory)\b", q):
        return None
    action = r"\b(?:show|display|draw|create|make|generate|give|render|provide|include|plot)\b"
    wants = bool(re.search(action, q))
    chart = bool(re.search(r"\b(?:visually|graphically|visualize|visualise)\b|^plot\b|^(?:(?:pie|bar|line) )?(?:chart|graph):", q)
                 or (wants and re.search(r"\b(?:chart|graph)\b", q))
                 or re.search(r"\b(?:chart|graph) (?:of|for|lo|ga|chupinchu)\b", q))
    place = bool(re.search(r"\b(?:on (?:a |the )?map|map (?:of|lo|chupinchu))\b|^map(?:\s*:|\s+[+-]?\d)", q)
                 or (wants and re.search(r"\bmap\b", q)))
    if chart == place:
        return None
    return "chart" if chart else "map"


def normal_visual_search(query, kind):
    """Avoid news searches for simple map commands and private data charts."""
    if not kind:
        return None
    if kind == "chart" and re.search(
            r"\b(?:my|our|these|provided|above|uploaded|sample|example|mock|private|confidential)\b"
            r"|@|https?://|[:=]\s*[$₹€£]?\d|\d\s*%|\d{7,}", query, re.I):
        return ""
    if re.search(r"\b(?:today|yesterday|tomorrow|latest|current|recent|news|live|where|when|event|venue)\b", query, re.I):
        return None
    if kind == "map":
        return ""
    subject = re.split(r"[?!;]|\.\s", query, 1)[0]
    subject = re.sub(r"^.*?\b(?:chart|graph|plot)\b\s*(?:of|for|with|showing|comparing)?\s*", "", subject, flags=re.I)
    return subject.strip(" .:")


def comparison_subjects(query):
    """Keep entity names separate so one result cannot satisfy the whole comparison."""
    text = re.sub(r"^(?:compare\s+)?(?:the\s+)?[^,;]{1,45}?\s+of\s+", "", query, flags=re.I)
    text = re.sub(r"^compare\s+", "", text, flags=re.I)
    if requested_unit(text):
        text = re.sub(r"\s+in\s+\w+(?:\s+in\s+(?:19|20)\d{2})?\s*$", "", text, flags=re.I)
    names = [re.sub(r"^the\s+", "", s.strip(" .:"), flags=re.I)
             for s in re.split(r",\s*(?:and\s+)?|\s+(?:and|vs\.?|versus|&)\s+", text, flags=re.I)]
    if len(names) > 1:
        # A shared plural noun after a coordinated list is not part of a
        # singular entity name (e.g. "X and Y rivers").
        names[-1] = re.sub(r"\b(river|mountain|lake|island|planet|ocean|sea)s$", r"\1", names[-1], flags=re.I)
    if 2 <= len(names) <= 8 and all(re.fullmatch(r"[\w][\w .’'()-]{0,65}", n) for n in names):
        return list(dict.fromkeys(names))
    return []


_ENTITY_TYPES = r"(?:mountains?|mounts?|rivers?|lakes?|oceans?|seas?|islands?|planets?)"


def _entity_aliases(label):
    """Match ordinary geographical name variants while retaining the original label."""
    aliases = {label}
    match = re.fullmatch(r"(?:Mount|Mt\.?)\s+(.+)", label, re.I)
    if match:
        aliases.update((match[1], "Mt. " + match[1], "Mount " + match[1]))
    match = re.fullmatch(r"(.+?)\s+(" + _ENTITY_TYPES + r")", label, re.I)
    if match:
        stem, noun = match.groups()
        aliases.update((stem, stem + " " + noun.rstrip("s")))
    return aliases


def _entity_name_pattern(label, query=""):
    aliases = _entity_aliases(label)
    if query:
        for other in comparison_names(query):
            if other.casefold() != label.casefold():
                ambiguous = {x.casefold() for x in _entity_aliases(other)}
                aliases = {x for x in aliases if x.casefold() not in ambiguous or x == label}
    return r"(?<!\w)(?:" + "|".join(re.escape(s) for s in sorted(aliases, key=len, reverse=True)) + r")(?!\w)"


def visual_query(query, kind):
    hint = {"map": "exact location latitude and longitude in decimal degrees",
            "chart": "numeric comparison, list each label: value with units"}.get(kind)
    if hint and len(query) + len(hint) + 2 <= 400:
        if kind == "chart":
            subject = normal_visual_search(query, kind)
            if subject and comparison_subjects(subject):
                # Search for the real measurement rather than chart tutorials.
                return subject
        return query + ". " + hint
    return query


_NUMBER = r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_PAIR = re.compile(
    rf"(?P<label>[\w][\w .&'’()/+-]{{0,55}}?)\s*(?:[:=–—]|\s+-\s+|\s+)\s*"
    rf"(?P<currency>[$₹€£]?)\s*(?P<number>{_NUMBER})\s*"
    r"(?P<unit>%|[a-zA-Z]{1,15})?\.?$")
_COORD = re.compile(
    r"(?<![\d.+-])(?:lat(?:itude)?\s*[:=]?\s*)?([+-]?\d{1,3}(?:\.\d+)?)\s*°?\s*([NS])?"
    r"(?:\s+latitude)?(?:\s*[,;]\s*|\s+)(?:and\s+)?(?:lon(?:gitude)?\s*[:=]?\s*)?"
    r"([+-]?\d{1,3}(?:\.\d+)?)\s*°?\s*([EW]\b)?(?!\d|\.\d)", re.I)


def coordinates(text):
    found = set()
    for m in _COORD.finditer(text):
        a, ns, b, ew = m.groups()
        if not ((ns and ew) or ("lat" in m[0].lower() and "lon" in m[0].lower())
                or ("," in m[0] and all(re.fullmatch(r"[+-]?\d+\.\d{3,}", v) for v in (a,b)))):
            continue
        if (ns and a.startswith("-")) or (ew and b.startswith("-")):
            continue
        lat = float(a) * (-1 if ns and ns.upper() == "S" else 1)
        lon = float(b) * (-1 if ew and ew.upper() == "W" else 1)
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            found.add((lat, lon))
    return found


def _near(a, b):
    # Allow rounding to 3 decimal places. Do not blend unrelated locations.
    dy = a[0] - b[0]
    dx = (a[1] - b[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy) * 111320 <= 90


def _distance(a, b):
    dy = a[0] - b[0]
    dx = ((a[1] - b[1] + 180) % 360 - 180) * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy) * 111320


def map_data(text, label, evidence=None):
    points = coordinates(text)
    if not points or len(points) > 20:
        return None
    if evidence is None:
        if len(points) != 1:
            return None
        lat, lon = points.pop()
    else:
        # A central reported point can agree with both ends of a rounding cluster.
        centers = [a for a in points if all(_near(a, b) for b in points)]
        sources = [coordinates(s) for s in evidence]
        def support(point):
            return sum(any(_near(point, other) for other in group) for group in sources)
        if not centers:
            # Extended landmarks can have several nearby reference points.
            # Require a unique stronger cluster and reject distant alternatives.
            centers = [p for p in points if support(p) >= 2
                       and all(_distance(p, other) <= 1000 for other in points)
                       and all(_near(p, other) or support(other) < support(p) for other in points)]
            if not centers:
                logging.getLogger(__name__).warning("Map skipped (coordinate disagreement)")
                return None
        best = max(sorted(centers), key=support)
        if not support(best):
            return None
        lat, lon = best
    return dict(lat=lat, lon=lon, zoom=12, label=label[:100],
                description=f"{lat:g}, {lon:g}")


_UNITS = {
    "m": ("meter", "metre"), "km": ("kilometer", "kilometre"),
    "kg": ("kilogram",), "ft": ("foot", "feet"), "%": ("percent", "percentage"),
    "cm": ("centimeter", "centimetre"), "mi": ("mile",),
}


def _unit(value):
    value = value.casefold()
    for key, names in _UNITS.items():
        if any(value in (name, name + "s") for name in names):
            return key
    return value


def requested_unit(query):
    units = {_unit(w) for w in re.findall(r"\b[a-zA-Z]+\b", query) if _unit(w) in _UNITS}
    return units.pop() if len(units) == 1 else ""


def comparison_text(reply):
    """Decode structured Normal Chat rows. Keep plain text compatibility for fallback providers."""
    missing = "I couldn't verify enough comparable data to draw this chart."
    if not isinstance(reply, str) or not reply.strip():
        return missing
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply.strip(), flags=re.I)
    if not raw.startswith("{"):
        return raw
    try:
        data = json.loads(raw)
        rows = data["rows"]
        if not isinstance(rows, list) or len(rows) > 30:
            return missing
        if not rows:
            return str(data.get("note") or missing)
        seen = {}
        for row in rows:
            label, number, unit = row["label"].strip(), row["value"], row["unit"].strip()
            if (not label or type(number) not in (int, float) or not math.isfinite(number)
                    or re.search(r"[\r\n:;]", label + unit)):
                return missing
            key = label.casefold()
            prefix = unit if unit in ("$", "₹", "€", "£") else ""
            line = f"{label}: {prefix}{number} {'' if prefix else unit}".strip()
            if key in seen and seen[key] != line:
                return "Conflicting values were returned for the same label."
            seen[key] = line
        return "\n".join(seen.values())
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
        return missing


def metric_matches(query, context):
    """Reject incompatible metrics even when they use the same unit."""
    def terms(text):
        return {"radiu" if w == "radii" else w.rstrip("s") for w in re.findall(r"[a-z]+", text.casefold())}
    requested, found = terms(query), terms(context)
    qualifiers = {"mean", "average", "median", "maximum", "minimum", "equatorial", "polar"}
    for group in (qualifiers, {"radius", "diameter", "height", "length", "width", "depth", "distance"}):
        group = {w.rstrip("s") for w in group}
        want, have = requested & group, found & group
        if want & {"mean", "average"}:
            want |= {"mean", "average"}
        if want and have and not have.issubset(want):
            return False
        if want and (want & qualifiers or requested & qualifiers) and not want & have:
            return False
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", query))
    return not years or bool(years.intersection(re.findall(r"\b(?:19|20)\d{2}\b", context)))


def reference_measurement(title, snippet, unit, query=""):
    """A title-scoped reference article may include a date before its measurement."""
    if not unit or not title or not re.match(re.escape(title) + r"(?!\w)", snippet, re.I):
        return None
    for m in re.finditer(r"(?<![\w.,])(" + _NUMBER + r")\s*([a-zA-Z]+|%)(?!\w)", snippet[:650]):
        if _unit(m[2]) != unit:
            continue
        context = snippet[:m.start()]
        if not metric_matches(query, context[-120:] + " " + _metric_suffix(snippet[m.end():])):
            continue
        if re.search(r"\b(?:after|than|versus|compared with|formerly|previously|not|between|"
                     r"nearby|away from|neighbouring|neighboring)\b", context, re.I):
            return None
        if re.match(r"\s+(?:away|from|north|south|east|west)\b", snippet[m.end():], re.I):
            return None
        return m[1]
    return None


_MEASUREMENT = re.compile(r"(?P<currency>[$\u20ac\u00a3\u20b9]?)\s*(?P<amount>" + _NUMBER +
                          r")(?!\d|[.,]\d)\s*(?:-(?=[a-zA-Z]))?(?P<unit>%|[a-zA-Z]+)?")
_METRICS = r"\b(?:mean|average|median|maximum|minimum|equatorial|polar|radius|diameters?|heights?|lengths?|widths?|depths?|distances?|weights?|populations?|areas?)\b"


def _metric_suffix(text):
    """Capture metric words immediately following a value without crossing claims."""
    text = re.sub(r"^\s*\([^)]{1,35}\)", "", text)
    match = re.match(r"\s*(?:in\s+|of\s+|(?:mean|average|equatorial|polar)\s+)?"
                     r"(?:diameters?|radius|radii|heights?|lengths?|widths?|depths?|distances?)\b",
                     text, re.I)
    return match[0] if match else ""


def _shared_heading(source, start):
    """Recognize a metric heading scoped to a list, not arbitrary prior prose."""
    heading = ""
    lines = source[:start].splitlines()[-8:]
    for index, line in enumerate(lines):
        m = re.match(r"^\s*(?:#+\s*)?([^:\n]{1,90}):", line)
        if m and re.search(_METRICS, m[1], re.I) and not re.search(r"\d\s*[a-zA-Z%]", m[1]):
            rest = line[m.end():]
            if not rest.strip() or re.search(r"\b[\w ]+:\s*\d", rest):
                heading = m[1]
        elif not line.strip() or re.match(r"^\s*#+", line) or (
                not re.search(r":\s*" + _NUMBER, line) and index != len(lines) - 1):
            heading = ""
    return heading


def _claims(label, unit, evidence, query, currency=""):
    """Extract local measurements, including explicit parenthetical alternate units."""
    name = re.compile(_entity_name_pattern(label, query), re.I)
    for source in (chunk for item in evidence for chunk in re.split(r"\s*\[\s*\.{3}\s*\]\s*", item)):
        for hit in name.finditer(source):
            tail = source[hit.end():hit.end()+110]
            match = _MEASUREMENT.search(tail)
            if not match:
                continue
            between = tail[:match.start()]
            # Parenthesized values and ordinary appositive measurement phrases.
            between = re.sub(r"^\s*,\s*(?=(?:standing|rising|measuring|at|with)\b)", "", between, flags=re.I)
            if between.strip() == "(" and re.match(r"\s*\)", tail[match.end():]):
                between = ":"
            prior = re.split(r"[.;!?\n]", source[max(0, hit.start()-65):hit.start()])[-1]
            # Discard context from another measurement in the same sentence.
            if re.search(_NUMBER + r"\s*(?:[a-zA-Z]+|%)", prior):
                prior = ""
            local = prior + " " + between + " " + _metric_suffix(tail[match.end():])
            # Local qualifiers take precedence over shared context.
            if not metric_matches(query, local):
                if re.search(_METRICS, local, re.I):
                    continue
                if not metric_matches(query, _shared_heading(source, hit.start()) + " " + local):
                    continue
            if re.search(r"[;\n|!?]|\.\s|,\s|[0-9]|\b(?:not|and|versus|vs|than|or|excluding)\b", between, re.I):
                continue
            if re.match(r"\s+(?:away|from|north|south|east|west)\b", tail[match.end():], re.I):
                continue
            candidates = [match]
            other = re.match(r"\s*\(\s*(" + _MEASUREMENT.pattern + r")\s*\)", tail[match.end():])
            if other:
                candidates.append(other)
            for candidate in candidates:
                actual = _unit(candidate["unit"] or "")
                if candidate["currency"] != currency or (unit and actual != unit):
                    continue
                if not unit and (actual in _UNITS or actual in ("million", "billion", "crore", "lakh")):
                    continue
                if re.fullmatch(r"\s*(?:is|measures|stands at|rises to|[:=\u2013\u2014-])?\s*", between, re.I) or re.search(_METRICS, between, re.I) or re.fullmatch(r"\s*(?:is|has|reaches|rises|stands|standing|rising|measuring|at|about|approximately|a|an|of|to|measures|high|tall)\b(?:\s+(?:is|has|reaches|rises|stands|standing|rising|measuring|at|about|approximately|a|an|of|to|measures|high|tall))*\s*", between, re.I):
                    yield Decimal(candidate["amount"].replace(",", ""))


def _equivalent(a, b, unit, currency):
    if a == b:
        return True
    if currency or unit not in _UNITS or unit == "%" or min(abs(a), abs(b)) < 100:
        return False
    coarse, fine = sorted((a, b), key=lambda n: n.as_tuple().exponent, reverse=True)
    return (coarse.as_tuple().exponent > fine.as_tuple().exponent
            and fine.quantize(Decimal(1).scaleb(coarse.as_tuple().exponent), rounding=ROUND_HALF_UP) == coarse)


def _claim_status(label, currency, number, unit, evidence, query):
    target = Decimal(number.replace(",", ""))
    values = list(_claims(label, unit, evidence, query, currency))
    if not values:
        return "missing"
    if any(not _equivalent(target, observed, unit, currency) for observed in values):
        return "conflicting"
    if any(not _equivalent(a, b, unit, currency) for a in values for b in values):
        return "conflicting"
    return "verified"


def _supported(label, currency, number, unit, evidence, query):
    return _claim_status(label, currency, number, unit, evidence, query) == "verified"


def reference_claims(label, snippet, unit, query):
    return list(_claims(label, unit, [_table_rows(snippet, query, source=True)], query))


def comparison_names(query):
    subject = normal_visual_search(query, "chart") or ""
    if not re.search(r"\bof\b", subject, re.I):
        return []
    return comparison_subjects(subject)


def comparison_sources(query, sources):
    names = comparison_names(query)
    if not names:
        return sources
    pattern = re.compile("|".join(_entity_name_pattern(n) for n in names), re.I)
    relevant = [s for s in sources if pattern.search(f"{s.get('title', '')} {s.get('content', '')}")]
    unit = requested_unit(query)
    def coverage(source):
        content = _table_rows(source.get("content", ""), query, source=True)
        return sum(bool(list(_claims(name, unit, [content], query))) for name in names)
    ranked = [(coverage(s), s) for s in relevant]
    measured = [(count, s) for count, s in ranked if count]
    # Keep reference pages available if no numerical evidence was retrieved.
    return [s for _, s in sorted(measured, key=lambda pair: pair[0], reverse=True)] if measured else relevant


def _table_rows(text, query, *, source=False):
    """Normalize tables with one unambiguous requested measurement column."""
    cells = [line.strip().strip("|").split("|") for line in text.splitlines() if "|" in line]
    if len(cells) < 3 or len(cells[0]) < 2 or any(len(row) != len(cells[0]) for row in cells):
        return text
    wanted = requested_unit(query)
    candidates = [i for i, header in enumerate(cells[0]) if i and metric_matches(query, header)
                  and (not wanted or requested_unit(header) == wanted)]
    if len(cells[0]) == 2 and not candidates and metric_matches(query, cells[0][1]) and not requested_unit(cells[0][1]):
        candidates = [1]  # Units may appear explicitly in the individual cells.
    if len(candidates) != 1:
        return text
    column = candidates[0]
    header = cells[0][column]
    rows = []
    for cells_row in cells[1:]:
        label, amount = cells_row[0], cells_row[column]
        if re.fullmatch(r"[-: ]+", amount):
            continue
        if not re.fullmatch(r"\s*" + _NUMBER + r"\s*(?:[a-zA-Z]+|%)?\s*", amount):
            return text
        unit = requested_unit(header) if amount.strip()[-1].isdigit() else ""
        prefix = header.strip() + " " if source else ""
        rows.append(f"{prefix}{label.strip()}: {amount.strip()} {unit}".strip())
    normalized = "\n".join(rows)
    return text + "\n" + normalized if source else normalized


def _sentence_rows(text, names, query):
    if not names or re.search(r"\b(?:not|disputed|conflict\w*|formerly|than|excluding)\b", text, re.I):
        return text
    rows = []
    for name in names:
        matches = list(re.finditer(
            _entity_name_pattern(name, query) + r"(?:'s)?\s*"
            r"((?:(?:is|has|a|an|at|of|stands|rises|to|measures|approximately|about|"
            r"mean|average|height|length|diameter|width|depth|radius|equatorial|polar)\s+){0,9})"
            r"[:=]?\s*(" + _NUMBER + r")\s*([a-zA-Z]+|%)(?!\w)", text, re.I))
        if len(matches) != 1 or _unit(matches[0][3]) not in _UNITS:
            return text
        m = matches[0]
        if m[1].strip() and not metric_matches(query, m[1]) and not re.fullmatch(
                r"(?:is|stands at|measures)", m[1].strip(), re.I):
            return text
        rows.append(f"{name}: {m[2]} {m[3]}")
    return "\n".join(rows)


def chart_data(text, query, evidence=None):
    """Use complete, consistently labelled series. Reject partial or mixed data."""
    def reject(reason):
        logging.getLogger(__name__).warning("Chart skipped (%s)", reason)
        return None
    names = []
    text = text.replace("**", "")
    if evidence is not None:
        names = comparison_names(query)
        text = _table_rows(text, query)
        text = _sentence_rows(text, names, query)
        evidence = [_table_rows(s.replace("**", ""), query, source=True) for s in evidence]
    parts = re.split(r"\n|;|,(?!\d{3}(?:\D|$))", text)
    rows = {}
    units = set()
    for part in parts:
        part = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", part.strip())
        if not re.search(r"\d", part):
            continue
        match = _PAIR.fullmatch(part)
        if not match:
            return reject("unparsed numeric row")
        label, currency, number, unit = match.groups()
        label = label.strip()
        unit = _unit(unit or "")
        if evidence is not None and not unit and not currency:
            unit = requested_unit(query)
        value = float(number.replace(",", ""))
        if not math.isfinite(value) or label.casefold() in rows:
            return reject("invalid or duplicate row")
        if evidence is not None and requested_unit(query) and unit != requested_unit(query):
            return reject("unit mismatch")
        if evidence is not None and not _supported(label, currency, number, unit, evidence, query):
            return reject("missing or conflicting source evidence")
        units.add(currency + unit.casefold())
        rows[label.casefold()] = (label, value)
    if not 2 <= len(rows) <= 30 or len(units) != 1:
        return reject("row count or mixed units")
    if names and set(rows) != {name.casefold() for name in names}:
        return reject("incomplete subject coverage")
    labels, values = zip(*rows.values())
    kind = re.search(r"\b(pie|line|bar)\b", query, re.I)
    kind = kind[1].lower() if kind else "bar"
    if kind == "pie" and (min(values) < 0 or sum(values) <= 0
                          or ("%" in units and not math.isclose(sum(values), 100, abs_tol=0.01))):
        return None
    count = re.search(r"\b(?:top|bottom|first|last)\s+(\d+)\b", query, re.I)
    if count and len(rows) != int(count[1]):
        return None
    return dict(chart_type=kind, title="Comparison", labels=list(labels),
                datasets=[dict(label=units.pop() or "Value", data=list(values))])


def supplied_visual(query, kind):
    if kind == "map":
        return map_data(query, "Provided coordinates")
    if kind == "chart":
        data = re.sub(r"^.*?\b(?:chart|graph|plot)\b\s*(?:of|for|with|showing)?\s*[:\-]?\s*",
                      "", query, count=1, flags=re.I)
        if not re.search(r"[:=%₹$€£]|\d\s*(?:kg|km|million|billion|crore)\b", data, re.I):
            return None
        return chart_data(data, query)


def recover_comparison(answer, query, sources):
    """Recover complete named measurements when the provider omitted numeric rows."""
    if isinstance(answer, str) and re.search(r"\d", answer):
        return answer
    names, unit = comparison_names(query), requested_unit(query)
    if not names or not unit:
        return answer
    evidence = [_table_rows(s.get("content", "").replace("**", ""), query, source=True) for s in sources]
    rows = []
    for name in names:
        values = list(_claims(name, unit, evidence, query))
        if not values or any(not _equivalent(a, b, unit, "") for a in values for b in values):
            return answer
        value = max(values, key=lambda n: n.as_tuple().exponent)
        rows.append(f"{name}: {value:f} {unit}")
    candidate = "\n".join(rows)
    return candidate if chart_data(candidate, query, evidence) else answer


def checked_chart_reply(answer, widget, query="", sources=None):
    if widget or not isinstance(answer, str):
        return answer
    if not sources:
        return "The search did not return enough source evidence for a chart."
    evidence = [_table_rows(s.get("content", "").replace("**", ""), query, source=True) for s in sources]
    names = comparison_names(query)
    parsed = _sentence_rows(_table_rows(answer.replace("**", ""), query), names, query)
    verified, missing, conflicts = [], [], []
    for line in re.split(r"\n|;|,(?!\d{3}(?:\D|$))", parsed):
        match = _PAIR.fullmatch(line.strip().lstrip("-* "))
        if not match:
            continue
        label, currency, number, unit = match.groups()
        unit = _unit(unit or "") or requested_unit(query)
        if names and label.casefold() not in {n.casefold() for n in names}:
            continue
        if requested_unit(query) and unit != requested_unit(query):
            missing.append(label)
            continue
        status = _claim_status(label, currency, number, unit, evidence, query)
        if status == "verified":
            verified.append(f"{label}: {currency}{number} {unit}".strip())
        elif status == "conflicting":
            conflicts.append(label)
        else:
            missing.append(label)
    if names:
        covered = {v.split(":")[0].casefold() for v in verified} | {v.casefold() for v in missing + conflicts}
        # A model may omit rows entirely despite usable source measurements.
        # Recover only a consistent set of explicit claims for the requested unit.
        unit = requested_unit(query)
        for name in names:
            if name.casefold() in covered:
                continue
            values = list(_claims(name, unit, evidence, query)) if unit else []
            if not values:
                missing.append(name)
            elif any(not _equivalent(a, b, unit, "") for a in values for b in values):
                conflicts.append(name)
            else:
                # Prefer the least precise agreeing value to avoid false precision.
                value = max(values, key=lambda n: n.as_tuple().exponent)
                verified.append(f"{name}: {value:f} {unit}")
    notes = []
    if conflicts:
        notes.append("The source values differ or disagree with the proposed answer for " + ", ".join(dict.fromkeys(conflicts)) + ".")
    if missing:
        notes.append("Comparable evidence is missing for " + ", ".join(dict.fromkeys(missing)) + ".")
    if not notes:
        notes.append("The returned data could not be organized into a complete, consistent chart.")
    return "\n".join((["Verified values:\n" + "\n".join(verified)] if verified else []) + notes + ["Chart omitted."])


def sourced_visual(kind, query, answer, sources):
    if not kind or not sources or not isinstance(answer, str) or not answer.strip():
        if kind == "chart":
            logging.getLogger(__name__).warning("Chart skipped (%s)", "no sources" if not sources else "empty answer")
        return None
    excerpts = [s.get("content", "") for s in sources]
    if kind == "map":
        return map_data(answer, answer.splitlines()[0], excerpts)
    return chart_data(answer, query, excerpts)
