"""What an airline does in a route headline: opens, resumes, adds to, reduces, delays or ends a service.

Only the first clause is read, because "X adds routes as Y cuts others" is news about X. Words that name one
action win over words such as "expands", which headlines use for new routes and for extra flights alike.
"""

import re

AIRCRAFT = r"(?:airbus |boeing |embraer )?(?:a\d{3}|7\d7|e1[79]\d|atr)"


def _pattern(*alternatives):
    return re.compile(r"\b(?:" + "|".join(alternatives) + r")\b")


OTHER_CLAUSE = re.compile(r"\s(?:as|while|after|following|despite|amid|ahead of)\s")
# Fines, ideas and explainers mention routes without changing one.
NOT_A_MOVE = _pattern(r"fined", r"fines", r"evaluates?", r"identifies", r"first class", r"when .*(?:flights|routes)")
CODESHARE = _pattern(r"codeshares?", r"interline")
ROUTE_WITH_CODESHARE = re.compile(r"\b(?:adds?|launch(?:es)?)\b(?:(?!codeshare).)*\b(?:routes?|flights?|service)\b(?:(?!codeshare).)*\b(?:with|and)\b.*codeshare")
DELAY = _pattern(r"postpones?", r"delays?", r"defers?", r"pushes back", r"moves .*(?:resumption|launch)")
EXTENDS = _pattern(r"extends?")
REARRANGES = _pattern(r"adjusts?", r"realigns?", r"restructures?", r"reshuffles", r"modif(?:y|ies)")
TO_SEASONAL = _pattern(r"(?:shifts?|converts?|restructures?) .*seasonal")
GAUGE_CHANGE = _pattern(
    r"(?:aircraft|equipment) changes", r"upgauges?", r"swaps?", r"a321xlr network",
    rf"(?:adds?|launch(?:es)?|schedules?|deploys?|removes?|extends?|concludes?) (?:first |(?:\d+|one)-seat )*{AIRCRAFT}[\w-]*(?! nonstop)",
)
NEW_ROUTE = _pattern(
    r"adds?", r"launch(?:es)?", r"introduces?", r"unveils?", r"inaugurates?", r"begins?", r"starts?", r"opens?", r"debuts?", r"initiates?",
    r"rolls out", r"new (?:[\w.'-]+ ){0,4}(?:routes?|services?|flights?|routings?|destinations?)", r"route (?:additions?|expansions?)", r"third route",
)
RESUMPTION = _pattern(r"resum(?:es?|ption)", r"restores?", r"restarts?", r"relaunch(?:es)?", r"revives?", r"returns? (?:to|of)", r"returned to", r"brings back")
SUSPENSION = _pattern(
    r"cancels?", r"cancellations?", r"cuts?", r"cutting", r"suspends?", r"suspensions?", r"axe[sd]?", r"drops?", r"ends", r"discontinues?", r"terminates?",
    r"pulls", r"trims .*routes",
)
REDUCTION = _pattern(r"reduc(?:es?|tions?)", r"slash(?:es)?", r"trims", r"capacity cuts?")
CAPACITY_UP = _pattern(
    r"increases?", r"boosts?", r"doubles?", r"triples?", r"restores? .*frequenc(?:y|ies)", r"expands? .*(?:frequenc(?:y|ies)|flights)",
    r"capacity expansions?", r"(?:bases?|adds?) \d+(?:st|nd|rd|th) aircraft",
)
SCHEDULE_CHANGE = _pattern(r"(?:routing|network|service|schedule) changes", r"year-round", r"updates?", r"shifts?")
EXPANDS = _pattern(r"expands?", r"expansions?", r"grows?", r"upgrades?")
PLANS_A_ROUTE = _pattern(r"(?:schedules?|plans?|prepares?|connects?|enhances?|targets?|eyes|announces?|reveals?|files) .*(?:routes?|services?|flights?|connectivity)")
LEAD_OPENS_ROUTE = _pattern(r"launch\w*", r"introduc\w*", r"addition of")


def _first_clause(text):
    return OTHER_CLAUSE.split(" ".join(str(text or "").lower().split()))[0]


def _extension(clause):
    """Extending a cut is still a cut; extending a service only moves its end date."""
    if SUSPENSION.search(clause):
        return "SUSPENSION"
    if REDUCTION.search(clause):
        return "REDUCTION"
    return "FREQ_BOOST" if CAPACITY_UP.search(clause) else "SCHEDULE_CHANGE"


def _clear_action(clause):
    if CODESHARE.search(clause) and not ROUTE_WITH_CODESHARE.search(clause):
        return "CODESHARE"
    if DELAY.search(clause):
        return "DELAY"
    if CAPACITY_UP.search(clause) and not GAUGE_CHANGE.search(clause) and re.search(r"restores?|aircraft", clause):
        return "FREQ_BOOST"
    if GAUGE_CHANGE.search(clause):
        return "GAUGE_CHANGE"
    if EXTENDS.search(clause):
        return _extension(clause)
    is_mixed = REARRANGES.search(clause) and SUSPENSION.search(clause) and NEW_ROUTE.search(clause)
    if is_mixed or TO_SEASONAL.search(clause):
        return "SCHEDULE_CHANGE"
    found = [(match.start(), order, action) for order, (action, pattern) in enumerate((
        ("SUSPENSION", SUSPENSION), ("REDUCTION", REDUCTION), ("RESUMPTION", RESUMPTION), ("FREQ_BOOST", CAPACITY_UP), ("NEW_ROUTE", NEW_ROUTE),
    )) if (match := pattern.search(clause))]
    return min(found)[2] if found else None


def _general_action(clause, lead):
    if SCHEDULE_CHANGE.search(clause) or REARRANGES.search(clause):
        return "SCHEDULE_CHANGE"
    if EXPANDS.search(clause):
        opens_route = "nonstop" in f"{clause} {lead}" and LEAD_OPENS_ROUTE.search(lead)
        return "NEW_ROUTE" if opens_route else "FREQ_BOOST"
    return "NEW_ROUTE" if PLANS_A_ROUTE.search(clause) else None


def classify(headline, source_title, lead):
    """The headline decides; the source title helps when the headline only says "expands"."""
    clauses = [_first_clause(headline), _first_clause(source_title)]
    if NOT_A_MOVE.search(clauses[0]):
        return None
    clear = [action for action in map(_clear_action, clauses) if action]
    if clear:
        return clear[0]
    lead = str(lead or "").lower()
    return next((action for clause in clauses if (action := _general_action(clause, lead))), None)
