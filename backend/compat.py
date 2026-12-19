"""Pure legacy-compatible title and CSV definitions; no legacy API imports."""

import re
from .grading import label as grade_label

def legacy_title(card: dict) -> str:
    """Ordered by what actually drives eBay search matches for sports cards:
    player name and year/set are what buyers type first, then parallel/RC/card
    number/print run narrow it down for someone already searching a specific
    card. Team is included only if there's room. Based on Cardlines' and Sports
    Card Investor's eBay title guides plus /r/sportscards seller writeups —
    all converge on player name leading (or immediately following year/set),
    with year, set, parallel, and RC as the other must-have terms.

    If the assembled title runs past eBay's 80-char limit, we drop from the end
    (lowest-priority fields first) rather than hard-truncating mid-word.
    """
    set_name = card.get("set_name", "") or ""
    year = str(card.get("year", "")) if card.get("year") else ""
    # Most set names already start with a year (e.g. "2021/22 Topps Chrome
    # Bundesliga"), so only add a separate year token if it's not already there.
    year_already_in_set = bool(re.match(r"^\d{4}(/\d{2})?\b", set_name))

    parts = []
    if card.get("player"):
        parts.append(card["player"])
    if year and not year_already_in_set:
        parts.append(year)
    if set_name:
        parts.append(set_name)
    if card.get("parallel"):
        parts.append(card["parallel"])
    if card.get("is_rookie"):
        parts.append("RC")
    if card.get("card_number"):
        parts.append(f"#{card['card_number']}")
    if card.get("print_run"):
        parts.append(f"/{card['print_run']}")
    if card.get("is_auto"):
        parts.append("AUTO")
    if card.get("is_relic"):
        parts.append("RELIC")
    if card.get("team"):
        parts.append(card["team"])

    title = " ".join(parts)
    while len(title) > 80 and len(parts) > 1:
        parts.pop()
        title = " ".join(parts)
    return title[:80]


def build_title(card: dict) -> str:
    """Reserve numbered-card and identifying details before shortening the set."""
    clean = lambda value: ' '.join(str(value or '').split())
    player = clean(card.get('player'))
    insert_words = clean(card.get('insert_name')).split()
    set_words = clean(card.get('set_name')).split()
    year = clean(card.get('year'))
    if re.match(r'^\d{4}(/\d{2})?\b', ' '.join(set_words)):
        year = ''
    parallel = clean(card.get('parallel')).split()
    if ' '.join(parallel).lower() in ('common', 'base', 'regular', 'standard'):
        parallel = []
    if insert_words:
        # Keep a separately reserved insert token even when extraction repeated it in the set.
        set_words = re.sub(r'(?<!\w)' + re.escape(' '.join(insert_words)) + r'(?!\w)', '',
                           ' '.join(set_words), flags=re.I).split()
    number = '#' + clean(card['card_number']) if card.get('card_number') else ''
    run = card.get('print_run')
    run = f'/{run}' if isinstance(run, int) and not isinstance(run, bool) and run > 0 else ''
    if run:
        parallel = re.sub(r'(?<!\d)' + re.escape(run) + r'(?!\d)', '', ' '.join(parallel)).split()
    flags = [label for key, label in (('is_rookie', 'RC'), ('is_auto', 'AUTO'), ('is_relic', 'RELIC')) if card.get(key)]
    team = clean(card.get('team'))
    graded = grade_label(card)
    def title():
        return ' '.join(part for part in (player, year, ' '.join(set_words), ' '.join(insert_words), ' '.join(parallel), run, *flags, number, graded, team) if part)
    if len(title()) > 80:
        team = ''
    # Collections is redundant set wording; retain brand and product names first.
    if len(title()) > 80:
        set_words = [word for word in set_words if word.lower() != 'collections']
    while len(title()) > 80 and len(set_words) > 2:
        set_words.pop()
    while len(title()) > 80 and parallel:
        parallel.pop()
    if len(title()) > 80:
        number = ''
    while len(title()) > 80 and flags:
        flags.pop()
    while len(title()) > 80 and set_words:
        set_words.pop()
    if len(title()) > 80:
        year = ''
    while len(title()) > 80 and len(insert_words) > 1:
        insert_words.pop()
    if len(title()) > 80 and insert_words:
        insert_words = [insert_words[0][:30]]
    if len(title()) > 80:
        # Even pathological player text cannot squeeze the complete /run out.
        reserved = ' '.join(part for part in (' '.join(insert_words), run, graded) if part)
        budget = 80 - len(reserved) - (1 if reserved else 0)
        words = player.split()
        while len(' '.join(words)) > budget and len(words) > 1:
            words.pop()
        player = ' '.join(words)[:budget]
    return title()

HEADER_ROW = "Action(SiteID=US|Country=US|Currency=USD|Version=1193|CC=UTF-8),Custom label (SKU),Category ID,Title,UPC,Price,Quantity,Item photo URL,Condition ID,Description,Format"

INFO_ROWS = [
    "#INFO,Version=0.0.2,Template= eBay-draft-listings-template_US,,,,,,,,",
    "#INFO Action and Category ID are required fields. 1) Set Action to Draft 2) Please find the category ID for your listings here: https://pages.ebay.com/sellerinformation/news/categorychanges.html,,,,,,,,,,",
    '"#INFO After you\'ve successfully uploaded your draft from the Seller Hub Reports tab, complete your drafts to active listings here: https://www.ebay.com/sh/lst/drafts",,,,,,,,,,',
    "#INFO,,,,,,,,,,",
]
