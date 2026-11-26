"""Synthetic fixtures only: a toy site file and a fake fetch over canned pages."""

import textwrap

import pytest

TOY_SITE = textwrap.dedent(
    '''
    """A toy site: the search page lists <a class="ad" data-id=.. data-price=..>title</a>."""
    from bs4 import BeautifulSoup


    def listings(source, fetch):
        soup = BeautifulSoup(fetch(source["url"]), "html.parser")
        for a in soup.select("a.ad"):
            yield {"id": a["data-id"], "url": "https://toy.test" + a["href"], "title": a.get_text(strip=True), "price": a["data-price"]}
    '''
)

SEARCH = """<html><body>
<a class="ad" data-id="1" data-price="300 €" href="/ad/1">Steel road bike</a>
<a class="ad" data-id="2" data-price="900 €" href="/ad/2">Carbon road bike</a>
<a class="ad" data-id="3" data-price="VB" href="/ad/3">Road bike, defekt</a>
</body></html>"""


def ad_page(n: int) -> str:
    return f"""<html><body><nav>menu</nav><main><h1>Ad {n}</h1><p>Toy text {n}.</p>
    <img src="/img/{n}a.jpg"><img src="/img/{n}b.jpg"><img src="/img/{n}a.jpg"></main></body></html>"""


class FakeFetch:
    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.calls: list[str] = []

    def __call__(self, url, form=None):
        self.calls.append(url)
        return self.pages[url]


@pytest.fixture
def sites_dir(tmp_path):
    folder = tmp_path / "sites"
    folder.mkdir()
    (folder / "toy.py").write_text(TOY_SITE)
    return folder


@pytest.fixture
def fetch():
    pages = {"https://toy.test/search": SEARCH}
    pages.update({f"https://toy.test/ad/{n}": ad_page(n) for n in (1, 2, 3)})
    return FakeFetch(pages)


VERDICT = {
    "verdict": "maybe",
    "summary": "Toy verdict.",
    "musts": [{"must": "A road bike", "status": "met", "evidence": "road bike"}],
    "red_flags": [],
    "price_view": "fair",
    "questions": ["Frame size?"],
}


class FakeModel:
    """A fake OpenAI-compatible endpoint that answers every call with `answer` and keeps the prompts."""

    def __init__(self, answer=None):
        self.answer = answer or VERDICT
        self.prompts: list[str] = []
        self.bodies: list[dict] = []

    def __call__(self, request):
        import json

        import httpx

        body = json.loads(request.content)
        self.bodies.append(body)
        content = body["messages"][0]["content"]
        self.prompts.append(content if isinstance(content, str) else content[0]["text"])
        return httpx.Response(200, json={"model": "fake-1", "choices": [{"message": {"content": json.dumps(self.answer)}}]})

    def backend(self):
        import httpx

        from adhound import Endpoint

        return Endpoint(base_url="https://model.test/v1", model="fake-1", api_key="k", transport=httpx.MockTransport(self))


@pytest.fixture
def model():
    return FakeModel()
