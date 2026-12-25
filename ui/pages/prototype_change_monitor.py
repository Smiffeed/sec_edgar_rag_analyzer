"""PROTOTYPE - throwaway, never merge to main. Wayfinder ticket: Change Alert and Watchlist screens (#7).

Question: what should an analyst see? Three variants on one route, switchable via ?variant=A|B|C:
  A  Inbox    - alert feed on the left, Section Change detail on the right, side-by-side passages
  B  Matrix   - Watchlist x Section grid of Change Scores, click a cell to open it below
  C  Briefing - one Filing read top to bottom as a report, inline redline, no separate detail screen

Run: streamlit run ui/pages/prototype_change_monitor.py
All companies, Filings and numbers are invented. State is in memory only.
"""
import difflib
import html

import streamlit as st

st.set_page_config(page_title="PROTOTYPE Change Monitor", layout="wide")

THRESHOLD = 0.20
VARIANTS = {"A": "Inbox", "B": "Matrix", "C": "Briefing"}
SECTIONS = ["Business", "Risk Factors", "Legal", "MD&A", "Market Risk", "Controls"]
ITEMS = {
    "10-K": dict(zip(SECTIONS, ["Item 1", "Item 1A", "Item 3", "Item 7", "Item 7A", "Item 9A"], strict=True)),
    "10-Q": dict(zip(SECTIONS, [None, "Pt II Item 1A", "Pt II Item 1", "Pt I Item 2", "Pt I Item 3", None], strict=True)),
}


def alert(score, cats, summary, passages, added, modified, removed, truncated=False):
    return dict(score=score, alert=True, cats=cats, summary=summary, passages=passages,
                added=added, modified=modified, removed=removed, truncated=truncated)


def quiet(score):
    return dict(score=score, alert=False)


def nc(reason):
    return dict(score=None, alert=False, reason=reason)


# passages: (kind, Predecessor text, current text)
FILINGS = [
    dict(ticker="NWND", company="Northwind Foods", form="10-K", period="FY2025", prior="FY2024", accepted="2026-12-23 16:32",
         xbrl=[("Revenue", 4210, 4655), ("Operating income", 212, 498), ("Long-term debt", 2980, 2310), ("Cash", 164, 402)],
         changes={
             "Business": quiet(0.06),
             "Risk Factors": alert(0.41, ["New risk", "Liquidity & capital"],
                 "Adds a going-concern-style warning about the 2027 term loan and a new dependency on a single cold-storage "
                 "provider. Tariff language is widened from one country to all imported packaging.",
                 [("added", "", "We may be unable to refinance our $1.2 billion term loan maturing in June 2027 on acceptable terms, "
                                "and a failure to do so could raise substantial doubt about our ability to continue as a going concern."),
                  ("added", "", "A single third-party provider operates 61% of our cold-storage capacity, and we do not have a contracted alternative."),
                  ("modified", "Tariffs on packaging imported from Mexico could increase our costs.",
                               "Tariffs on packaging imported from any of our supplier countries have increased, and could further increase, our costs."),
                  ("removed", "The COVID-19 pandemic could continue to disrupt our workforce and distribution network.", "")],
                 1840, 620, 410, truncated=True),
             "Legal": quiet(0.09),
             "MD&A": alert(0.33, ["Outlook change", "Liquidity & capital"],
                 "Margin guidance moves from expansion to contraction, and management now expects to need a covenant waiver in 2026.",
                 [("modified", "We expect gross margin to expand by 50 to 100 basis points in fiscal 2025.",
                               "We expect gross margin to contract by 100 to 150 basis points in fiscal 2026."),
                  ("added", "", "We expect to seek a waiver of the leverage covenant under our credit agreement during the second half of 2026."),
                  ("removed", "We believe cash from operations will be sufficient to fund our obligations for at least twelve months.", "")],
                 730, 910, 300),
             "Market Risk": quiet(0.12),
             "Controls": alert(0.52, ["Controls"],
                 "Discloses a material weakness in inventory accounting. Last year's Filing concluded controls were effective.",
                 [("modified", "Management concluded that our internal control over financial reporting was effective.",
                               "Management concluded that our internal control over financial reporting was not effective due to a material weakness."),
                  ("added", "", "The material weakness relates to the reconciliation of inventory held at third-party warehouses.")],
                 290, 60, 0)}),
    dict(ticker="HLXB", company="Helix Biologics", form="10-Q", period="Q3 2026", prior="Q3 2025", accepted="2026-12-22 07:05",
         xbrl=[("Revenue", 88, 61), ("R&D expense", 140, 131), ("Cash", 512, 690)],
         changes={
             "Risk Factors": quiet(0.04),
             "Legal": alert(0.64, ["Litigation & regulatory"],
                 "First disclosure of a Department of Justice civil investigative demand about speaker-program payments.",
                 [("added", "", "In August 2026 we received a civil investigative demand from the U.S. Department of Justice seeking documents "
                                "about payments to healthcare professionals under our speaker programs."),
                  ("modified", "We are not currently party to any material legal proceedings.",
                               "Except as described above, we are not currently party to any material legal proceedings.")],
                 210, 25, 0),
             "MD&A": quiet(0.17),
             "Market Risk": nc("Pointer Section: text only refers to another document")}),
    dict(ticker="CRDN", company="Cardinal Rail", form="10-K", period="FY2025", prior="FY2024", accepted="2026-12-18 17:10",
         xbrl=[("Revenue", 9120, 8990), ("Operating income", 2710, 2654), ("Long-term debt", 11200, 11150)],
         changes={
             "Business": alert(0.24, ["Business change"],
                 "The intermodal terminal business is now described as held for sale and dropped from the segment list.",
                 [("removed", "Our Intermodal Terminals segment operates 14 inland facilities.", ""),
                  ("added", "", "In November 2025 the Board approved a plan to sell our intermodal terminal operations.")],
                 340, 120, 690),
             "Risk Factors": quiet(0.11), "Legal": quiet(0.02), "MD&A": quiet(0.14),
             "Market Risk": quiet(0.03), "Controls": quiet(0.01)}),
    dict(ticker="SOLX", company="Solaxis Energy", form="10-K", period="FY2025", prior="none", accepted="2026-12-15 16:48",
         xbrl=[("Revenue", 301, None)],
         changes={s: nc("No Predecessor: first 10-K since the IPO") for s in SECTIONS}),
    dict(ticker="PLMR", company="Palmer Retail Group", form="10-Q", period="Q3 2026", prior="Q3 2025", accepted="2026-12-10 16:15",
         xbrl=[("Revenue", 1530, 1498), ("Inventory", 610, 540)],
         changes={"Risk Factors": quiet(0.03), "Legal": quiet(0.05), "MD&A": quiet(0.16), "Market Risk": quiet(0.02)}),
]
# On the Watchlist but never ingested: the empty state every screen has to survive.
PENDING = [("VRTA", "Verta Semiconductors")]

ALERTS = [(f, s) for f in FILINGS for s in SECTIONS if f["changes"].get(s, {}).get("alert")]

st.html("""<style>
.p{padding:.55rem .75rem;border-radius:6px;margin:.2rem 0;line-height:1.5;border-left:3px solid transparent}
.add{background:rgba(46,160,67,.13);border-color:#2ea043}.del{background:rgba(248,81,73,.12);border-color:#f85149}
.none{background:rgba(128,128,128,.07);opacity:.65;font-style:italic}
.p ins,.r ins{background:rgba(46,160,67,.35);text-decoration:none;border-radius:3px;padding:0 2px}
.p del,.r del{background:rgba(248,81,73,.32);border-radius:3px;padding:0 2px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:.6rem}
.r{line-height:1.75;font-size:1.02rem;margin:.5rem 0}
.tag{display:inline-block;padding:.05rem .55rem;border-radius:99px;border:1px solid rgba(128,128,128,.45);font-size:.8rem;margin-right:.3rem}
.muted{opacity:.7;font-size:.86rem}
.st-key-switcher{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);z-index:9999;width:auto!important;
 background:#111;border-radius:99px;padding:.35rem .9rem;box-shadow:0 4px 18px rgba(0,0,0,.4)}
.st-key-switcher *{color:#fff!important}.st-key-switcher button{background:#333;border:0}
.block-container{padding-bottom:7rem}
</style>""")


# ---------- small shared helpers (content only, no shared layout) ----------
def words(old, new):
    """Word-level diff: (old with <del>, new with <ins>, one merged redline)."""
    a, b = old.split(), new.split()
    left, right, merged = [], [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        x, y = html.escape(" ".join(a[i1:i2])), html.escape(" ".join(b[j1:j2]))
        if op == "equal":
            left.append(x)
            right.append(y)
            merged.append(y)
        else:
            if x:
                left.append(f"<del>{x}</del>")
                merged.append(f"<del>{x}</del>")
            if y:
                right.append(f"<ins>{y}</ins>")
                merged.append(f"<ins>{y}</ins>")
    return " ".join(left), " ".join(right), " ".join(merged)


def item(f, s):
    return f"{ITEMS[f['form']][s]} {s}"


def tags(c):
    return "".join(f'<span class="tag">{html.escape(t)}</span>' for t in c["cats"])


def ask(f, s, key):
    """Stub drill-down. The real one retrieves only from this Section and its Predecessor Section."""
    q = st.chat_input(f"Ask about this change in {f['ticker']} {item(f, s)}", key=f"ask_{key}")
    if q:
        st.chat_message("user").text(q)
        st.chat_message("assistant").text(
            f"(stub) Answer drawn only from {item(f, s)} in {f['period']} and {f['prior']}, quoting the passages it used.")


def xbrl_rows(f):
    rows = []
    for name, now, before in f["xbrl"]:
        pct = f"{(now - before) / before:+.0%}" if before else "no prior"
        rows.append({"$M": name, f["period"]: now, f["prior"]: before, "Change": pct})
    return rows


def goto(**params):
    for k, v in params.items():
        st.query_params[k] = v


# ---------- A: Inbox ----------
def variant_a():
    with st.sidebar:
        st.subheader("Watchlist")
        picked = st.pills("Companies", [f["ticker"] for f in FILINGS] + [t for t, _ in PENDING],
                          selection_mode="multi", label_visibility="collapsed")
        for t, name in PENDING:
            st.caption(f"{t} {name}: ingesting, no Filings yet")
        st.text_input("Add company", placeholder="Ticker or CIK")
        cats = st.multiselect("Category", sorted({c for f, s in ALERTS for c in f["changes"][s]["cats"]}))
        order = st.radio("Order", ["Newest first", "Highest Change Score"])
    rows = [(f, s) for f, s in ALERTS if (not picked or f["ticker"] in picked)
            and (not cats or set(cats) & set(f["changes"][s]["cats"]))]
    if order != "Newest first":
        rows.sort(key=lambda r: -r[0]["changes"][r[1]]["score"])

    feed, detail = st.columns([1, 2.3], gap="large")
    with feed:
        st.subheader(f"Change Alerts ({len(rows)})")
        if not rows:
            st.info("No Change Alerts for this selection. Filings may still have been checked; see their Change Scores in the Matrix.")
            return
        current = st.session_state.get("a_open")
        if current not in [(f["ticker"], s) for f, s in rows]:
            current = (rows[0][0]["ticker"], rows[0][1])
        for f, s in rows:
            key, c = (f["ticker"], s), f["changes"][s]
            with st.container(border=True):
                if st.button(f"{f['ticker']}  {item(f, s)}", key=f"a_{key}", width="stretch",
                             type="primary" if key == current else "secondary"):
                    st.session_state.a_open = key
                    st.rerun()
                st.html(f'<div class="muted">{f["form"]} {f["period"]}<br>{f["accepted"][:10]} | score {c["score"]:.2f}</div>{tags(c)}')
    f, s = next(r for r in rows if (r[0]["ticker"], r[1]) == current)
    c = f["changes"][s]
    with detail:
        st.subheader(f"{f['company']}: {item(f, s)}")
        st.html(f'<div class="muted">{f["form"]} {f["period"]} compared with {f["prior"]} | accepted {f["accepted"]} ET</div>{tags(c)}')
        st.html(f"<p>{html.escape(c['summary'])}</p>")
        m = st.columns(4)
        m[0].metric("Change Score", f"{c['score']:.2f}", help=f"0 = same text, 1 = fully different. Alerts start at {THRESHOLD:.2f}.")
        m[1].metric("Words added", c["added"])
        m[2].metric("Words modified", c["modified"])
        m[3].metric("Words removed", c["removed"])
        if c["truncated"]:
            st.warning("The summary covers only the largest changed passages; this Section Change was too long to send in full.")
        st.html(f'<div class="two"><b>{f["prior"]} (Predecessor)</b><b>{f["period"]}</b></div>')
        for kind, old, new in c["passages"]:
            l, r, _ = words(old, new)
            left = f'<div class="p del">{l}</div>' if old else '<div class="p none">not in Predecessor</div>'
            right = f'<div class="p add">{r}</div>' if new else '<div class="p none">removed</div>'
            st.html(f'<div class="muted">{kind}</div><div class="two">{left}{right}</div>')
        with st.expander("Financial context (XBRL)"):
            st.dataframe(xbrl_rows(f), hide_index=True)
        st.link_button("Open Filing on SEC.gov", "https://www.sec.gov/edgar/search/")
        ask(f, s, "a")


# ---------- B: Matrix ----------
def variant_b():
    st.subheader("Watchlist: latest Filing per company")
    st.caption(f"Each cell is a Change Score. Filled = Change Alert. NC = Not comparable. Alerts start at {THRESHOLD:.2f}.")
    widths = [2.2, 1.6] + [1] * len(SECTIONS)
    for col, name in zip(st.columns(widths), ["Company", "Filing", *SECTIONS], strict=True):
        col.markdown(f"**{name}**")
    for f in FILINGS:
        cols = st.columns(widths, vertical_alignment="center")
        cols[0].html(f"<b>{f['ticker']}</b> <span class='muted'>{f['company']}</span>")
        cols[1].html(f"<span class='muted'>{f['form']} {f['period']}<br>{f['accepted'][:10]}</span>")
        for col, s in zip(cols[2:], SECTIONS, strict=True):
            c = f["changes"].get(s)
            if c is None:
                col.html("<span class='muted'>not scored</span>")
            elif col.button("NC" if c["score"] is None else f"{c['score']:.2f}", key=f"b_{f['ticker']}_{s}", width="stretch",
                            type="primary" if c["alert"] else "secondary", help=c.get("reason") or ", ".join(c.get("cats", ["No alert"]))):
                st.session_state.b_open = (f["ticker"], s)
    for t, name in PENDING:
        st.html(f"<b>{t}</b> <span class='muted'>{name}: ingesting, no Filings yet</span>")

    st.divider()
    ticker, s = st.session_state.get("b_open", ("NWND", "Controls"))
    f = next(x for x in FILINGS if x["ticker"] == ticker)
    c = f["changes"][s]
    st.subheader(f"{ticker} {item(f, s)}: {f['period']} vs {f['prior']}")
    if c["score"] is None:
        st.info(f"Not comparable. {c['reason']}.")
        return
    if not c["alert"]:
        st.info(f"Change Score {c['score']:.2f}, below the alert threshold. No passages or summary are produced for this Section Change.")
        return
    main, side = st.columns([2.2, 1], gap="large")
    with side:
        st.html(tags(c))
        st.html(f"<p>{html.escape(c['summary'])}</p>")
        if c["truncated"]:
            st.caption("Summary covers only the largest changed passages.")
        st.dataframe(xbrl_rows(f), hide_index=True)
        st.link_button("Open Filing on SEC.gov", "https://www.sec.gov/edgar/search/")
    with main:
        kinds = ["added", "modified", "removed"]
        for tab, kind in zip(st.tabs([f"{k.title()} ({sum(p[0] == k for p in c['passages'])})" for k in kinds]), kinds, strict=True):
            with tab:
                hits = [p for p in c["passages"] if p[0] == kind]
                if not hits:
                    st.caption(f"No {kind} passages.")
                for _, old, new in hits:
                    l, r, _m = words(old, new)
                    st.html((f'<div class="p del">{l}</div>' if old else "") + (f'<div class="p add">{r}</div>' if new else ""))
        ask(f, s, "b")


# ---------- C: Briefing ----------
def variant_c():
    names = {f"{f['ticker']} {f['form']} {f['period']}": f for f in FILINGS}
    _, page, _ = st.columns([1, 3.2, 1])
    with page:
        f = names[st.selectbox("Filing", names, format_func=lambda n: f"{n} ({sum(c['alert'] for c in names[n]['changes'].values())} alerts)")]
        hot = [(s, c) for s, c in f["changes"].items() if c["alert"]]
        st.title(f"What changed at {f['company']}")
        st.html(f'<div class="muted">{f["form"]} {f["period"]} compared with {f["prior"]} | accepted {f["accepted"]} ET</div>')
        if not hot:
            st.info("No Change Alerts in this Filing.")
        for s, c in sorted(hot, key=lambda x: -x[1]["score"]):
            st.header(item(f, s))
            st.html(f'{tags(c)}<span class="muted">Change Score {c["score"]:.2f}</span><p style="font-size:1.1rem">{html.escape(c["summary"])}</p>')
            if c["truncated"]:
                st.caption("Summary covers only the largest changed passages.")
            for _, old, new in c["passages"]:
                st.html(f'<div class="r">{words(old, new)[2]}</div>')
            with st.popover("Ask about this change"):
                ask(f, s, f"c_{f['ticker']}_{s}")
        st.header("Key figures")
        st.dataframe(xbrl_rows(f), hide_index=True)
        st.header("Everything else")
        for s, c in f["changes"].items():
            if not c["alert"]:
                st.html(f"<b>{item(f, s)}</b> <span class='muted'>"
                        + (f"Not comparable. {c['reason']}" if c["score"] is None else f"Change Score {c['score']:.2f}, no alert") + "</span>")
        st.link_button("Open Filing on SEC.gov", "https://www.sec.gov/edgar/search/")


variant = st.query_params.get("variant", "A").upper()
variant = variant if variant in VARIANTS else "A"
st.caption("PROTOTYPE: invented companies and numbers, nothing is saved.")
{"A": variant_a, "B": variant_b, "C": variant_c}[variant]()

keys = list(VARIANTS)
i = keys.index(variant)
with st.container(key="switcher", horizontal=True, vertical_alignment="center", width="content"):
    st.button("Prev", on_click=goto, kwargs={"variant": keys[i - 1]}, shortcut="Left")
    st.markdown(f"**{variant} ({VARIANTS[variant]})**", width="content")
    st.button("Next", on_click=goto, kwargs={"variant": keys[(i + 1) % 3]}, shortcut="Right")
