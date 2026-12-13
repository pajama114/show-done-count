"""
デッキ一覧の「復習」列の右に「完了」列を追加するアドオン。

完了 = 今日 学習/復習したカードのうち、今日はもう出題されないカードの枚数（重複なし）。
  - 「もう一度」で学習中に戻ってまだ今日出てくるカードは数えない
  - 同じカードを何回回答しても 1 枚
  - 親デッキには子デッキの分も合算
"""

from __future__ import annotations

import re

import anki.lang
from aqt import mw
from aqt.deckbrowser import DeckBrowser

COLOR = "#a855f7"  # 紫

_counts_by_did: dict[int, int] = {}


def _title() -> str:
    """Anki の表示言語に合わせた見出し（日本語以外は英語）"""
    lang = anki.lang.current_lang or ""
    return "完了" if lang.startswith("ja") else "Done"


def _compute_counts() -> dict[int, int]:
    col = mw.col
    sched = col.sched
    today = sched.today
    day_cutoff = sched.day_cutoff  # 次の日の区切り（エポック秒）
    day_start_ms = (day_cutoff - 86400) * 1000

    rows = col.db.all(
        f"""
        select c.did, count()
        from cards c
        where c.id in (
            select distinct cid from revlog where id > ? and ease > 0
        )
        and not (
               (c.queue = 1 and c.due < ?)          -- 当日中の学習中
            or (c.queue in (2, 3) and c.due <= ?)   -- 今日期日の復習/日跨ぎ学習
            or c.queue = 0                          -- 新規に戻ったもの
        )
        group by c.did
        """,
        day_start_ms,
        day_cutoff,
        today,
    )
    return {did: cnt for did, cnt in rows}


def _count_for_deck(did: int) -> int:
    try:
        ids = mw.col.decks.deck_and_child_ids(did)
    except Exception:
        ids = [did]
    return sum(_counts_by_did.get(i, 0) for i in ids)


# --- デッキ一覧の描画をラップ ---------------------------------------------

_orig_render_tree = DeckBrowser._renderDeckTree
_orig_render_node = DeckBrowser._render_deck_node

_OPTS_TD = re.compile(r"<td[^>]*class=['\"]?opts['\"]?")
_OPTS_TH = re.compile(r"<th[^>]*class=['\"]?optscol['\"]?")

# Anki 標準の CSS はデッキ名の幅を「画面幅 - 300px（3 列 + 歯車の分）」に制限している。
# 完了列の分（約 80px）も差し引き、長いデッキ名は「…」で省略して横にはみ出さないようにする。
_STYLE = """<style>
td.decktd {
    min-width: clamp(6em, calc(100vw - 380px), 15em);
    max-width: calc(100vw - 380px);
    text-overflow: ellipsis;
}
/* inline-block のままだと名前全体が「…」に置き換わってしまう */
td.decktd a.deck { display: inline; }
</style>"""


def _render_tree(self, top, *args, **kwargs):
    global _counts_by_did
    try:
        _counts_by_did = _compute_counts()
    except Exception as e:  # 失敗しても一覧は普通に表示する
        print("show_done_count:", e)
        _counts_by_did = {}
    html = _orig_render_tree(self, top, *args, **kwargs)
    th = f"<th class=count>{_title()}</th>"
    m = _OPTS_TH.search(html)
    if m:
        html = _STYLE + html[: m.start()] + th + html[m.start():]
    return html


def _render_node(self, node, *args, **kwargs):
    html = _orig_render_node(self, node, *args, **kwargs)
    # 自分の行は子デッキの行より先に出力されるので、最初の opts セルの直前に挿入
    m = _OPTS_TD.search(html)
    if not m:
        return html
    cnt = _count_for_deck(node.deck_id)
    color = COLOR if cnt else "#999"
    td = f"<td align=end><span style='color:{color}'>{cnt}</span></td>"
    return html[: m.start()] + td + html[m.start():]


DeckBrowser._renderDeckTree = _render_tree
DeckBrowser._render_deck_node = _render_node


# --- デッキの概要画面（デッキをクリックした画面）-------------------------

from aqt.overview import Overview

_orig_overview_table = Overview._table


def _overview_table(self, *args, **kwargs):
    html = _orig_overview_table(self, *args, **kwargs)
    if not html:
        return html
    try:
        global _counts_by_did
        _counts_by_did = _compute_counts()
        cnt = _count_for_deck(mw.col.decks.get_current_id())
    except Exception as e:
        print("show_done_count:", e)
        return html
    # 「復習」行を含む内側の表の閉じタグの直前に行を追加
    pos = html.find("review-count")
    end = html.find("</table>", pos) if pos != -1 else -1
    if end == -1:
        return html
    row = (
        f"<tr><td>{_title()}:</td>"
        f"<td><b><span style='color:{COLOR}'>{cnt}</span></b></td></tr>"
    )
    return html[:end] + row + html[end:]


Overview._table = _overview_table


# --- レビュー画面の下部（0 + 7 + 1130 の右）------------------------------

from aqt.reviewer import Reviewer

_orig_remaining = Reviewer._remaining


def _remaining(self, *args, **kwargs):
    html = _orig_remaining(self, *args, **kwargs)
    if not html:  # 「残り枚数を表示」がオフのとき
        return html
    try:
        global _counts_by_did
        _counts_by_did = _compute_counts()
        cnt = _count_for_deck(mw.col.decks.get_current_id())
    except Exception as e:
        print("show_done_count:", e)
        return html
    return (
        html
        + "&nbsp;<span style='color:#aaa'>|</span>&nbsp;"
        + f"<span style='color:{COLOR}'>{cnt}</span>"
    )


Reviewer._remaining = _remaining
