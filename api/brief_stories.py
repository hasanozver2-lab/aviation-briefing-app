"""Briefs: stories whose publisher gives only a headline.

With no text to work from the model can only write general sentences, so such a story is listed as its
headline and a link to the publisher, and costs no model call. It is written once a source with text arrives.
"""

try:
    from . import language, narrative
except ImportError:
    import language
    import narrative


STATUS_BRIEF = "brief"
TURKISH = "tr"
# Below this many characters a feed gives a teaser, not facts to write from.
MIN_SOURCE_CHARS = 120


def _has_text_to_write_from(story):
    if story.get("basis") == narrative.BASIS_HEADLINE_ONLY:
        return False
    return len(narrative._best_source_text(story, MIN_SOURCE_CHARS)) >= MIN_SOURCE_CHARS


def _needs_translation(story):
    source = story.get("original_source") or {}
    title = source.get("title") or story.get("headline", "")
    return language.article_language(source.get("source_name"), title) == TURKISH


def split_off(stories):
    """Mark the briefs among the unwritten stories; returns the stories that go on to the model step."""
    to_write = []
    for story in stories:
        is_written = story.get("narrative_status") == narrative.NARRATIVE_DONE
        if is_written or _has_text_to_write_from(story) or _needs_translation(story):
            if story.get("narrative_status") == STATUS_BRIEF:
                story["narrative_status"] = narrative.NARRATIVE_PENDING
            to_write.append(story)
            continue
        if story.get("narrative_generated_at"):      # reopened by a score change or a new headline
            story["narrative_status"] = narrative.NARRATIVE_DONE
            continue
        story.update(narrative_status=STATUS_BRIEF, lead="")
    return to_write
