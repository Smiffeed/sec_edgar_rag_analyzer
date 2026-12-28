# Change monitor screens

Decided 2026-12-25 in the wayfinder ticket [Change Alert and Watchlist screens](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/7) (fields per screen are in its resolution comment). The prototype is on the `prototype/change-alert-screens` branch and is never merged.

- Home is a Watchlist x Section grid of Change Scores, latest Filing per company. Filled cells are Change Alerts, so there is no separate feed.
- Each cell opens its own detail page with side-by-side passages. Inline redline and the one-Filing briefing layout were tried and dropped.
- No "reviewed" state in v1, so the `app` schema holds only the Watchlist.
- Streamlit runs bare expressions through its "magic" display: a bare tuple such as `a.append(x), b.append(y)` prints "None None" on the page.
