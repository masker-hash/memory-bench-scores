#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收一条成绩：解析 issue 正文 → 校验 → 合并进 scores.json → 重算前 500 → 写 RANK.md → 回复并关闭。
只用标准库，不联网查库。所有数字都能从正文里复算，榜公开可核。
"""

import json
import os
import re
import urllib.request
from datetime import datetime, timezone

TOP_N = 500
# 题库指纹 → (题库版本, 题数)。同一份题库只认这几个；对不上就拒收。
# 062 的两个老指纹是 0.23 / 0.25-62 题口径，页面现在提交的永远是 92 题全集那个。
FP_VER = {
    "80a16ddce7aa4b3a": ("0.23", 62),
    "188e519c1c2f2a31": ("0.25", 62),
    "9283479580288d26": ("0.25", 78),
    "06577d22d916335a": ("0.25", 92),
}
FP_OK = set(FP_VER)
# 06577d22d916335a 是「当前题库全集」的指纹：页面不管跑 12/62/78/92 都提交这一个，所以它对任何题量都成立。
# 其余三个是按题集算的老指纹，必须和自己的题数对上。
FP_FREE = {"06577d22d916335a"}
QSET_OK = (12, 62, 78, 92)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCORES = os.path.join(ROOT, "scores.json")
RANK = os.path.join(ROOT, "RANK.md")
NUM = re.compile(r"-?\d+(?:\.\d+)?")


def num(s, default=None):
    if s is None:
        return default
    m = NUM.search(str(s))
    return float(m.group()) if m else default


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def parse_body(body):
    """两种格式都认：表单的「### 字段 / 空行 / 值」，自由文本的「字段：值」。"""
    body = body or ""
    kv = {}
    for part in re.split(r"(?m)^#{2,3}\s+", body)[1:]:
        lines = part.splitlines()
        if not lines:
            continue
        key = norm(lines[0])
        val = norm(" ".join(l for l in lines[1:] if l.strip()))
        if key:
            kv[key] = val
    for line in body.splitlines():
        m = re.match(r"^\s*[\-*>]?\s*([^：:\n]{1,24})[：:]\s*(.+?)\s*$", line)
        if m:
            key = norm(m.group(1))
            if key and key not in kv:
                kv[key] = m.group(2)
    return kv


def pick(kv, names):
    for want in names:
        for key, val in kv.items():
            if want == key or want in key:
                return val
    return None


def load():
    try:
        with open(SCORES, encoding="utf-8") as f:
            data = json.load(f)
        return data.get("items", []) if isinstance(data, dict) else (data or [])
    except Exception:
        return []


def save(items):
    payload = {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(items),
        "items": items,
    }
    with open(SCORES, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def sort_all(items):
    """组内排序：@1 → @3 → 提交时间。题数不参与比较——分母不同的分没法比，靠分组隔开。"""
    return sorted(
        items,
        key=lambda it: (-it.get("at1", 0), -(it.get("at3") or 0), it.get("created", "")),
    )


def group_of(it):
    return (int(it.get("n") or 0), (it.get("fp") or ""))


def group_label(key):
    n, fp = key
    ver = FP_VER.get(fp, (None, None))[0]
    return "%d 题%s" % (n, (" · 题库 " + ver) if ver else "")


def dedupe(items):
    seen, out = set(), []
    for it in items:
        who = (it.get("author") or "").lower()
        if who and who in seen:
            continue
        if who:
            seen.add(who)
        out.append(it)
    return out


def write_rank(ranked, total):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    groups = {}
    for it in ranked:
        groups.setdefault(group_of(it), []).append(it)
    ncount = {}
    for k in groups:
        ncount[k[0]] = ncount.get(k[0], 0) + 1
    lines = [
        "# 记忆库评测 · 成绩榜",
        "",
        "最后更新：%s　·　共收到 %d 条（同一人只留最好一条）　·　按题量分组，每组排前 %d 名" % (stamp, total, TOP_N),
        "",
        "不同题量的成绩**分开排**：12 题和 78 题的分母不一样，混在一张表里比不出东西。",
        "",
    ]
    if not ranked:
        lines += ["暂无成绩。", ""]
    for key in sorted(groups, key=lambda k: (-k[0], k[1])):
        rows = groups[key]
        title = group_label(key)
        if ncount[key[0]] > 1 and key[1]:
            title += " · 指纹 " + key[1][:4]
        lines += [
            "## %s（%d 条）" % (title, len(rows)),
            "",
            "| # | 库名 | @1 | @3 | 配置 | 交上来的人 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for i, it in enumerate(rows[:TOP_N], 1):
            at3 = it.get("at3")
            lines.append(
                "| %d | %s | %s%% | %s | %s | @%s |"
                % (
                    i,
                    it.get("name", ""),
                    it.get("at1"),
                    ("%s%%" % at3) if at3 is not None else "—",
                    it.get("lib", "") or "—",
                    it.get("author", ""),
                )
            )
        lines.append("")
    lines += ["规则见 README。组内分数相同，按 @3 → 提交时间硬排。", ""]
    with open(RANK, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def api(repo, token, path, payload=None, method="POST"):
    url = "https://api.github.com/repos/%s/%s" % (repo, path)
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "bench-bot")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read() or b"{}"
    try:
        return json.loads(raw)
    except Exception:
        return {}


def main():
    body = os.environ.get("ISSUE_BODY", "")
    author = os.environ.get("ISSUE_AUTHOR", "")
    number = int(os.environ.get("ISSUE_NUMBER") or 0)
    created = os.environ.get("ISSUE_CREATED") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    repo = os.environ.get("GITHUB_REPOSITORY", "masker-hash/memory-bench-scores")
    token = os.environ.get("GITHUB_TOKEN", "")

    kv = parse_body(body)
    name = re.sub(r"[|<>`\[\]]", "", norm(pick(kv, ["库名", "名字", "name"])))[:24]

    raw = pick(kv, ["分数", "@1", "rate"]) or ""
    pair = re.search(r"(\d+(?:\.\d+)?)\s*%?\s*[（(]?\s*(\d+)\s*/\s*(\d+)", raw)
    if pair:
        at1, hit, n = float(pair.group(1)), int(pair.group(2)), int(pair.group(3))
    else:
        at1 = num(raw)
        hit = num(pick(kv, ["命中"]))
        n = num(pick(kv, ["题数", "共"]))
    at3 = num(pick(kv, ["前三条", "@3"]))
    if at3 is None:
        m3 = re.search(r"前三条\s*(\d+(?:\.\d+)?)\s*%", body)
        if m3:
            at3 = float(m3.group(1))
    fp = norm(pick(kv, ["指纹", "fp"])).lower()
    lib = norm(pick(kv, ["配置", "lib"]))[:120]
    ver = norm(pick(kv, ["题库版本", "版本", "ver"]))[:60]
    note = norm(pick(kv, ["备注", "note"]))[:200]

    bad = []
    if not name:
        bad.append("没写库名")
    if at1 is None:
        bad.append("没写分数")
    elif not (0 <= at1 <= 100):
        bad.append("分数不在 0~100 之间：%s" % at1)
    if not n:
        bad.append("没写题数（12 / 62 / 78 / 92）")
    elif int(n) not in QSET_OK:
        bad.append("题数 %d 不在 12 / 62 / 78 / 92 里" % int(n))
    if n and hit is not None and abs(hit / n * 100 - at1) > 1.5:
        bad.append("分数和命中数对不上：%d/%d = %.1f%%，写的是 %s%%" % (hit, n, hit / n * 100, at1))
    if at3 is not None and at1 is not None and at1 > at3 + 0.01:
        bad.append("@1（%s%%）不可能高于 @3（%s%%）" % (at1, at3))
    if not fp:
        bad.append("没写题库指纹。指纹是核对「我们考的是同一套题」的唯一凭据，页面会自动填，别删这一段")
    elif fp not in FP_OK:
        bad.append("题库指纹对不上（%s）。说明题目被改过，或者页面是旧的——换成最新的题库页面重跑一次" % fp)
    elif fp not in FP_FREE and n and FP_VER[fp][1] != int(n):
        bad.append("指纹和题数对不上：这个指纹是 %d 题口径的，你写的是 %d 题" % (FP_VER[fp][1], int(n)))

    items = [it for it in load() if int(it.get("issue") or 0) != number]
    if not bad:
        items.append(
            {
                "issue": number,
                "name": name,
                "at1": at1,
                "at3": at3,
                "hit": int(hit) if hit is not None else None,
                "n": int(n),
                "fp": fp,
                "ver": ver,
                "lib": lib,
                "note": note,
                "author": author,
                "created": created,
            }
        )
    save(items)

    ranked = dedupe(sort_all(items))
    write_rank(ranked, len(items))

    if bad:
        msg = "这条没收：\n\n" + "\n".join("- " + b for b in bad)
        msg += "\n\n改好后直接编辑这条 issue，机器人会重跑一次。"
    else:
        mine = next((it for it in ranked if it["issue"] == number), None)
        grp = group_of({"n": n, "fp": fp})
        in_group = [it for it in ranked if group_of(it) == grp]
        head = "%s 组" % group_label(grp)
        if mine is None:
            msg = "收到了，但你已经有一条更好的成绩在榜上，这条不入榜。"
        else:
            rank = in_group.index(mine) + 1
            if rank <= TOP_N:
                msg = "收到了，**%s 第 %d 名**（这一组共 %d 条）。\n\n`@1` %s%%　`@3` %s　题数 %d\n\n榜在 [RANK.md](../blob/main/RANK.md)，每组只显示前 500 名。" % (
                    head,
                    rank,
                    len(in_group),
                    at1,
                    ("%s%%" % at3) if at3 is not None else "—",
                    int(n),
                )
            else:
                msg = "收到了，%s 第 %d 名（这一组共 %d 条）——**在前 500 之外，没进榜**。\n\n想再试：同一组里分数才算比；换个题量会进另一组，不同题量的分不混在一起排。" % (
                    head,
                    rank,
                    len(in_group),
                )
    print(msg)

    if token:
        api(repo, token, "issues/%d/comments" % number, {"body": msg})
        api(repo, token, "issues/%d" % number, {"state": "closed", "state_reason": "completed"}, method="PATCH")


if __name__ == "__main__":
    main()
