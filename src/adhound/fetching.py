"""The fetch every site file receives: fetch(url, form=None) -> page body, over fetch-ladder."""

from collections.abc import Callable

Fetch = Callable[..., str]

# Seconds between two requests to one host (fetch-ladder paces across processes too).
GAP_S = 3.0


def session_fetch(gap_s: float = GAP_S) -> Fetch:
    """A fetch over one fetch_ladder.Session; raises fetch_ladder.FetchFailed."""
    from fetch_ladder import Session

    session = Session(gap_s=gap_s)
    return lambda url, form=None: session.fetch(url, form=form).body
