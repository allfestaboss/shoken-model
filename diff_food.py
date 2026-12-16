#!/usr/bin/env python3
"""版と版を突き合わせて、閉店を取り出す。

Foursquare の date_closed は現実の閉店を測っていなかった（人口が減る県ほど
閉店が多いはずなのに相関が +0.44 と逆符号で、閉店年が2017-18年に山を作る）。
食品衛生申請等システムの廃業年月日も、欄ができたばかりで0.26%しか入っていない。

残る道は**版の差分**。このデータは上書き更新されるので、
前の版に居て次の版に居ない事業所＝その間に営業をやめた事業所になる。

  消えた   … 次の版に行番号が無い。廃業・許可失効・掲載同意の取り下げのいずれか
  廃業印   … 次の版に居るが廃業年月日が付いた。こちらは理由が確定している

「掲載同意の取り下げ」が混ざるのが弱点で、閉店と区別できない。だから
**消えた件数は閉店数の上限**として扱い、廃業印のほうを本命の系列にする。
両方を出して差を見れば、混入がどの程度かも見える。

  python3 diff_food.py 2026-07 2026-09     ->  data/food_closed.csv
  python3 diff_food.py                     # 最も古い版と最も新しい版
"""
import csv
import gzip
import sys
from pathlib import Path

from parse_food import DINING, MOBILE, SNAP, clean

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

# 版をまるごと dict に載せる旧方式は、100万行×2版で 3.3GB まで膨らみ、
# 2026-11-20 に VPS（6GB・170コンテナ同居）で OOM で落ちた。
# いまは1行ずつ流し読みし、手元に持つのは「行番号の集合」と
# 「出力に使う飲食の行」だけにする（数百MB）。結果は旧方式と1バイトも違わない。


def versions() -> list:
    return sorted(d for d in SNAP.glob("*") if d.is_dir())


def rows(src: Path):
    """版のディレクトリを1行ずつ返す。gz でも素の CSV でも読める。読む順は旧 load() と同じ。"""
    for path in sorted(list(src.glob("*_food_business_all.csv.gz"))
                       + list(src.glob("*_food_business_all.csv"))):
        op = gzip.open if path.suffix == ".gz" else open
        with op(path, "rt", encoding="utf-8-sig", errors="replace", newline="") as f:
            yield from csv.DictReader(f)


def is_marked(r) -> bool:
    return bool((r.get("廃業年月日") or "").strip())


def usable(r) -> bool:
    return (clean(r["営業の種類"]).startswith(DINING)
            and not any(w in clean(r["業態"]) for w in MOBILE)
            and bool((r["緯度"] or "").strip()) and bool((r["経度"] or "").strip()))


def main() -> None:
    vs = versions()
    if len(sys.argv) > 2:
        a, b = SNAP / sys.argv[1], SNAP / sys.argv[2]
    elif len(vs) >= 2:
        a, b = vs[0], vs[-1]
    else:
        print(f"版が {len(vs)} 個しかない（{[v.name for v in vs]}）。")
        print("差分には2つ以上の版が要る。fetch_food.py は毎月12日・26日に走る設定。")
        return

    print(f"{a.name} と {b.name} を突き合わせる")

    # 次の版: 行番号の集合と、廃業印つきの行（同じ行番号が重なれば後の行が勝つ＝旧 dict と同じ）
    new_keys = set()
    new_marked = {}
    for r in rows(b):
        k = r.get("行番号")
        if not k:
            continue
        new_keys.add(k)
        if is_marked(r):
            new_marked[k] = r if usable(r) else None
        else:
            new_marked.pop(k, None)

    # 前の版: 行番号の並び（初出の位置・後の値）と、消えた行
    old_order = {}
    old_marked = set()
    gone = {}
    for r in rows(a):
        k = r.get("行番号")
        if not k:
            continue
        old_order[k] = None
        if is_marked(r):
            old_marked.add(k)
        else:
            old_marked.discard(k)
        if k not in new_keys:
            gone[k] = r if usable(r) else None

    print(f"  {a.name}: {len(old_order):,} 件 / {b.name}: {len(new_keys):,} 件")
    n_marked = sum(1 for k in old_order if k in new_marked and k not in old_marked)
    n_added = sum(1 for k in new_keys if k not in old_order)
    print(f"\n  消えた   {len(gone):,}（閉店数の上限。掲載同意の取り下げを含む）")
    print(f"  廃業印   {n_marked:,}（廃業年月日が付いた。理由が確定している）")
    print(f"  増えた   {n_added:,}（新規開業。初回許可年月日で年が分かる）")

    marked = [new_marked[k] for k in old_order if k in new_marked and k not in old_marked]
    out = []
    for kind, items in (("消えた", gone.values()), ("廃業印", marked)):
        for r in items:
            if r is not None:
                out.append({"種別": kind, "自治体コード": r["自治体コード"],
                            "市区町村名": r["市区町村名"], "業態": clean(r["業態"]),
                            "緯度": r["緯度"], "経度": r["経度"],
                            "初回許可年月日": r["初回許可年月日"],
                            "廃業年月日": r.get("廃業年月日", ""),
                            "前の版": a.name, "次の版": b.name})

    path = DATA / "food_closed.csv"
    if out:
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
            w.writeheader()
            w.writerows(out)
        print(f"\n-> {path}  飲食で座標のあるもの {len(out):,} 件")
    else:
        print("\n閉店として取り出せるものが無い（同じ版どうしを比べた場合はこれが正しい）")

if __name__ == "__main__":
    main()
