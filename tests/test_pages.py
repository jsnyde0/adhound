import pytest
from bs4 import BeautifulSoup

from adhound import pages

PAGE = """<!doctype html><html><head><title>t</title><script>x()</script></head><body>
<header>Site header</header><nav><a href="/home">Home</a></nav>
<main>
  <h1>Toy  road
  bike</h1>
  <p>Steel frame, <b>size 56</b>.<br>Rides well.</p>
  <ul><li>Brakes new</li><li><a href="/more">More photos</a></li></ul>
  <img src="/img/1.jpg"><img src="data:image/png;base64,xx"><img>
  <p><a href="https://shop.test/x">https://shop.test/x</a> <a href="#top">top</a> <a href="mailto:a@b.test">mail</a></p>
  <form><button>Send</button></form>
  <!-- a comment -->
  <h3>   </h3>
</main>
<footer>Footer</footer></body></html>"""


def test_generic_scope_then_text():
    soup = BeautifulSoup(PAGE, "html.parser")
    got = pages.text(pages.generic_scope(soup), "https://toy.test/ad/1")
    assert got == "\n".join(
        [
            "# Toy road bike",
            "Steel frame, size 56.",
            "Rides well.",
            "- Brakes new",
            "- More photos (https://toy.test/more)",
            "[image: https://toy.test/img/1.jpg]",
            "https://shop.test/x top mail",
        ]
    )


def test_generic_scope_falls_back_to_body_and_strips_chrome():
    soup = BeautifulSoup("<body><nav>n</nav><div>Only body</div></body>", "html.parser")
    assert pages.text(pages.generic_scope(soup), "https://toy.test/") == "Only body"


def test_generic_scope_without_body_raises():
    with pytest.raises(ValueError, match="no body"):
        pages.generic_scope(BeautifulSoup("", "html.parser"))


def test_image_line_inside_list_item_stands_alone():
    soup = BeautifulSoup('<ul><li><img src="a.jpg"></li></ul>', "html.parser")
    assert pages.text(soup, "https://toy.test/") == "[image: https://toy.test/a.jpg]"


def test_scope_drops_renames_and_raises():
    html = '<div id="ad"><h1>T</h1><span class="ad-banner">x</span><button class="c">Call</button></div>'
    found = pages.scope(BeautifulSoup(html, "html.parser"), "toy", "#ad", "h1", drop=".ad-banner", rename={"button": "p"})
    assert pages.text(found, "https://toy.test/") == "# T\nCall"
    with pytest.raises(ValueError, match="toy: page lacks its block or title"):
        pages.scope(BeautifulSoup("<div id='ad'></div>", "html.parser"), "toy", "#ad", "h1")


def test_facts_under_title_moves_facts_first():
    soup = BeautifulSoup("<div><h1>T</h1><p>body</p><p id='f'>fact</p></div>", "html.parser")
    pages.facts_under_title(soup.h1, soup.select_one("#f"))
    assert pages.text(soup, "https://toy.test/") == "# T\nfact\nbody"


def test_bounded_raises_past_limit():
    seen = []
    with pytest.raises(ValueError, match="toy: pages exceeds 3"):
        for n in pages.bounded("toy", "pages", 3):
            seen.append(n)
    assert seen == [1, 2, 3]
