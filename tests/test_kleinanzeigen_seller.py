"""Kleinanzeigen detail text carries the seller facts the ad page shows: commercial or
private, account age, rating and badges, ads online. Replayed on synthetic fixtures."""

from pathlib import Path

import pytest

from adhound.sites import kleinanzeigen

FIX = Path(__file__).parent / "fixtures"
CARD = {"site": "kleinanzeigen", "id": "2001", "url": "https://www.kleinanzeigen.de/s-anzeige/x/2001"}


def detail(name):
    return kleinanzeigen.detail(dict(CARD), lambda url, form=None: (FIX / name).read_text())


def seller_block(text):
    lines = text.split("\n")
    return lines[lines.index("## Seller") :]


def test_private_seller_facts_close_the_text():
    got = detail("kleinanzeigen_ad_private_seller.html")
    assert seller_block(got["text"]) == [
        "## Seller",
        "- Commercial seller: no",
        "- Account active since: 15.03.2014",
        "- Rating: Sehr zuverlässig, Schnelle Antwort",
        "- Ads online: 7",
    ]


def test_commercial_seller_ad_count_outside_the_contact_box():
    got = detail("kleinanzeigen_ad_commercial_seller.html")
    assert seller_block(got["text"]) == [
        "## Seller",
        "- Commercial seller: yes",
        "- Account active since: 11.09.2019",
        "- Rating: TOP Freundlich",
        "- Ads online: 45",
    ]


def test_rated_seller_names_every_badge_with_plain_spaces():
    got = detail("kleinanzeigen_ad_rated_seller.html")
    assert seller_block(got["text"]) == [
        "## Seller",
        "- Commercial seller: no",
        "- Account active since: 02.06.2016",
        "- Rating: OK Zufriedenheit, Sehr freundlich",
        "- Ads online: 12",
    ]


def test_unrated_seller_says_rating_none():
    got = detail("kleinanzeigen_ad_unrated_seller.html")
    assert seller_block(got["text"]) == [
        "## Seller",
        "- Commercial seller: no",
        "- Account active since: 05.01.2026",
        "- Rating: none",
        "- Ads online: 1",
    ]


def test_seller_type_falls_back_to_the_poster_type_in_the_page_script():
    html = (FIX / "kleinanzeigen_ad_commercial_seller.html").read_text().replace("Gewerblicher Nutzer", "")
    got = kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)
    assert "- Commercial seller: yes" in got["text"].split("\n")


def test_seller_type_falls_back_to_the_poster_type_private():
    html = (FIX / "kleinanzeigen_ad_private_seller.html").read_text().replace("Privater Nutzer", "")
    got = kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)
    assert "- Commercial seller: no" in got["text"].split("\n")


def test_poster_type_fallback_reads_the_html_escaped_form():
    html = (FIX / "kleinanzeigen_ad_commercial_seller.html").read_text().replace("Gewerblicher Nutzer", "")
    html = html.replace('posterType: "COMMERCIAL"', "posterType&quot;:[0,&quot;PRIVATE&quot;]")
    got = kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)
    assert "- Commercial seller: no" in got["text"].split("\n")


def test_no_seller_box_no_seller_block():
    got = detail("kleinanzeigen_ad_no_seller.html")
    assert "## Seller" not in got["text"]
    assert got["text"] == "# Toy bell\n## 5 €\nRings."


def test_seller_facts_stay_text_not_facts():
    assert "facts" not in detail("kleinanzeigen_ad_private_seller.html")


# The newer page layout: same anchor ids, utility-class markup, badges as plain spans.


def test_new_layout_ad_reads_every_field():
    got = detail("kleinanzeigen_ad_new_rated_seller.html")
    assert got["text"].split("\n") == [
        "# Toy gravel bike",
        "## 480 € VB",
        "12345 Toyland - Toytown",
        "- Art Herren",
        "- Zustand Sehr Gut",
        "Size 54.",
        "New tyres.",
        "T (https://www.kleinanzeigen.de/s-bestandsliste.html?userId=5)",
        "Toy Rider (https://www.kleinanzeigen.de/s-bestandsliste.html?userId=5)",
        "4.8(12)",
        "TOP Zufriedenheit (https://help.toy.test/rating)Besonders freundlich (https://help.toy.test/friendly)Sehr zuverlässig (https://help.toy.test/reliable)",
        "Privater Nutzer",
        "Aktiv seit 07.08.2015",
        "## Seller",
        "- Commercial seller: no",
        "- Account active since: 07.08.2015",
        "- Rating: TOP Zufriedenheit, Besonders freundlich, Sehr zuverlässig",
        "- Reviews: 4.8 (12)",
        "- Ads online: 9",
    ]
    assert got["images"] == ["https://img.toy.test/n1.jpg?rule=$_59.AUTO", "https://img.toy.test/n2.jpg?rule=$_59.AUTO"]


def test_new_layout_unrated_seller_says_rating_none():
    got = detail("kleinanzeigen_ad_new_unrated_seller.html")
    assert seller_block(got["text"]) == [
        "## Seller",
        "- Commercial seller: no",
        "- Account active since: 03.02.2026",
        "- Rating: none",
        "- Ads online: 2",
    ]


def test_new_layout_commercial_seller_with_a_single_ad_online():
    got = detail("kleinanzeigen_ad_new_commercial_seller.html")
    assert seller_block(got["text"]) == [
        "## Seller",
        "- Commercial seller: yes",
        "- Account active since: 21.10.2022",
        "- Rating: OK Zufriedenheit, Zuverlässig",
        "- Ads online: 1",
    ]


@pytest.mark.parametrize("name", ["kleinanzeigen_ad_new_rated_seller.html", "kleinanzeigen_ad_rated_seller.html"])
def test_badge_words_in_markup_the_parser_does_not_know_fail_loud(name):
    html = (FIX / name).read_text().replace('class="truncate ', 'class="clip ').replace("userbadge-tag", "userchip")
    with pytest.raises(ValueError, match="kleinanzeigen: seller box .* rating badge"):
        kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)


def test_one_unread_badge_among_read_ones_fails_loud():
    html = (FIX / "kleinanzeigen_ad_new_rated_seller.html").read_text().replace('class="truncate ', 'class="clip ', 1)
    with pytest.raises(ValueError, match="kleinanzeigen: seller box .* rating badge"):
        kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)


def test_seller_box_without_an_account_age_fails_loud():
    html = (FIX / "kleinanzeigen_ad_new_unrated_seller.html").read_text().replace("Aktiv seit", "Dabei seit")
    with pytest.raises(ValueError, match="kleinanzeigen: seller box lacks 'Aktiv seit <date>'"):
        kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)


def test_new_layout_status_pill_in_the_name_row_is_seller_status_not_a_rating_badge():
    got = detail("kleinanzeigen_ad_new_super_seller.html")
    assert seller_block(got["text"]) == [
        "## Seller",
        "- Commercial seller: no",
        "- Seller status: SUPER",
        "- Account active since: 14.04.2018",
        "- Rating: OK Zufriedenheit",
        "- Reviews: 5.0 (3)",
        "- Ads online: 4",
    ]


def test_old_layout_super_user_badge_is_seller_status():
    html = (FIX / "kleinanzeigen_ad_rated_seller.html").read_text()
    html = html.replace("Toy Lender</a>", 'Toy Lender</a><span class="userprofile-vip-superuser-badge" id="viewad-super-user-badge">SUPER</span>')
    got = kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)
    assert seller_block(got["text"])[1:4] == [
        "- Commercial seller: no",
        "- Seller status: SUPER",
        "- Account active since: 02.06.2016",
    ]


def test_old_layout_empty_super_user_badge_gives_no_status_line():
    html = (FIX / "kleinanzeigen_ad_rated_seller.html").read_text()
    html = html.replace("Toy Lender</a>", 'Toy Lender</a><span class="userprofile-vip-superuser-badge" id="viewad-super-user-badge"></span>')
    got = kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)
    assert not any(line.startswith("- Seller status") for line in got["text"].split("\n"))


# A seller or company whose name holds a badge word: the name never counts as a badge.
NAMED = [
    ("kleinanzeigen_ad_rated_seller.html", "Toy Lender"),
    ("kleinanzeigen_ad_unrated_seller.html", "Toy Newcomer"),
    ("kleinanzeigen_ad_commercial_seller.html", "Toy Bike Shop"),
    ("kleinanzeigen_ad_new_rated_seller.html", "Toy Rider"),
    ("kleinanzeigen_ad_new_unrated_seller.html", "Toy Starter"),
    ("kleinanzeigen_ad_new_commercial_seller.html", "Toy Workshop"),
    ("kleinanzeigen_ad_new_commercial_seller.html", "Toy Mechanic"),
    ("kleinanzeigen_ad_new_super_seller.html", "Toy Keeper"),
]


@pytest.mark.parametrize(("name", "seller"), NAMED)
def test_a_badge_word_in_the_seller_name_never_trips_the_guard(name, seller):
    plain = detail(name)
    html = (FIX / name).read_text().replace(seller, "Freundlich Zuverlässig Zufriedenheit")
    got = kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)
    assert seller_block(got["text"]) == seller_block(plain["text"])


def test_new_layout_seller_without_a_star_score_has_no_reviews_line():
    got = detail("kleinanzeigen_ad_new_commercial_seller.html")
    assert not any(line.startswith("- Reviews") for line in got["text"].split("\n"))


def test_unknown_shape_error_names_the_ad_url():
    html = (FIX / "kleinanzeigen_ad_new_unrated_seller.html").read_text().replace("Aktiv seit", "Dabei seit")
    with pytest.raises(ValueError, match=CARD["url"]):
        kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)


def test_seller_lines_takes_the_ad_url():
    import inspect

    assert inspect.signature(kleinanzeigen.seller_lines).parameters["url"].default is inspect.Parameter.empty


def _new_rated_with_badge_row(where):
    """The new-layout rated fixture with its badge row moved: above the name row, or inside it."""
    html = (FIX / "kleinanzeigen_ad_new_rated_seller.html").read_text()
    start = html.index('<div class="flex flex-wrap gap-xsmall pb-xsmall">')
    end = html.index('<div class="space-y-xsmall', start)
    row = html[start:end]
    html = html[:start] + html[end:]
    name = '<div class="flex items-center gap-xsmall pb-xsmall">'
    if where == "first":
        return html.replace(name, row + name, 1)
    return html.replace(name, name + row, 1)


@pytest.mark.parametrize("where", ["first", "inside"])
def test_a_badge_row_in_the_name_row_position_fails_loud_not_as_seller_status(where):
    html = _new_rated_with_badge_row(where)
    with pytest.raises(ValueError, match=r"kleinanzeigen: seller box .*status.*" + CARD["url"]):
        kleinanzeigen.detail(dict(CARD), lambda url, form=None: html)


def test_a_real_status_pill_still_prints_status_and_rating_unchanged():
    lines = seller_block(detail("kleinanzeigen_ad_new_super_seller.html")["text"])
    assert "- Seller status: SUPER" in lines
    assert "- Rating: OK Zufriedenheit" in lines
