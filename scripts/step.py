"""擂台的一步：讀某一場的控制檔和戰況，決定下一步，或什麼都不做。

賽制（參考華語辯論常見的奧瑞岡式）：
  1. 立論：正方、反方
  2. 質詢：反方提問、正方回答、正方提問、反方回答
  3. 駁論：正方、反方
  4. 自由辯論：正方、反方一來一回，共 max 來回（max 為 0 就一直打到按結束）
  5. 結辯：反方先、正方最後
  6. 評審判決：勝負、理由、逐字引用關鍵發言
  每個階段講完，評審打一次分（各 1～10 分）；自由辯論每 5 來回也打一次。
  按「結束」：目前階段還沒打分就先打分，接著雙方結辯，最後判決。

每一場有自己的控制檔 controls/<id>.json，只由網頁寫入：
  {"id": "2026-11-26_153000-1", "topic": "辯題", "cmd": "run|pause|end|stop", "max": 3}
  stop 是放棄：不再打、不判決，網頁顯示「中斷」。

用法：
  python3 scripts/step.py plan <id>   印出下一步的種類：speech / score / verdict / close / none
  python3 scripts/step.py run <id>    執行這一步（speech、score、verdict 會呼叫 claude）

每一場只寫自己的檔案（debates/<id>.md、quota/<id>.json），很多場同時打也不會互相蓋掉。
"""
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONTROLS = ROOT / "controls"
DEBATES = ROOT / "debates"
PROMPT = ROOT / "prompt.md"
QUOTAS = ROOT / "quota"

MAX_CAP = 30            # 自由辯論來回數上限（有上限時）
UNLIMITED_SAFETY = 200  # 無限模式的保險：自由辯論打到 200 來回就自動進結辯
SCORE_EVERY = 5         # 自由辯論每幾來回打一次分
ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{4,6}(-\d{1,2})?$")

STAGES = ["立論", "質詢", "駁論", "自由辯論", "結辯"]
# 各階段固定的發言順序（自由辯論另外處理）
ORDER = {
    "立論": [("正方", "立論"), ("反方", "立論")],
    "質詢": [("反方", "提問"), ("正方", "回答"), ("正方", "提問"), ("反方", "回答")],
    "駁論": [("正方", "駁論"), ("反方", "駁論")],
    "結辯": [("反方", "結辯"), ("正方", "結辯")],
}
STAGE_RE = re.compile(r"^## (立論|質詢|駁論|自由辯論|結辯|評審判決)\s*$")
SPEECH_RE = re.compile(r"^\*\*(正方|反方)｜([^*]+)\*\*：")
SCORE_RE = re.compile(r"^### 評審打分")


def load_control(cid):
    """讀 controls/<id>.json，id 或格式不對就當作沒有。"""
    if not ID_RE.match(str(cid or "")):
        return None
    try:
        c = json.loads((CONTROLS / f"{cid}.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    if not isinstance(c, dict) or c.get("id") != cid:
        return None
    topic = " ".join(str(c.get("topic", "")).split())[:200]
    if not topic:
        return None
    # stop：放棄這場，不再打也不判決（卡住時用，不花額度）
    cmd = c.get("cmd") if c.get("cmd") in ("run", "pause", "end", "stop") else "pause"
    try:
        mx = int(c.get("max", 3))
    except (TypeError, ValueError):
        mx = 3
    mx = 0 if mx <= 0 else min(MAX_CAP, mx)
    out = {"id": c["id"], "topic": topic, "cmd": cmd, "max": mx}
    # rematch：同題再戰時，記住是哪一場的再戰
    if ID_RE.match(str(c.get("rematch", ""))):
        out["rematch"] = c["rematch"]
    return out


def debate_path(c):
    return DEBATES / f"{c['id']}.md"


def read_log(path):
    """把戰況檔讀成事件清單：[(stage, kind, who, role)]，kind 是 speech 或 score。"""
    log, stage, ended, legacy = [], None, False, False
    if not path.exists():
        return log, ended, legacy
    for line in path.read_text(encoding="utf-8").splitlines():
        m = STAGE_RE.match(line)
        if m:
            stage = m[1]
            ended = ended or stage == "評審判決"
            continue
        if line.startswith("## 主持人結算"):  # 舊版格式
            ended = True
        if line.startswith("## 第 "):
            legacy = True
        m = SPEECH_RE.match(line)
        if m and stage:
            log.append((stage, "speech", m[1], m[2].strip()))
        elif SCORE_RE.match(line) and stage:
            log.append((stage, "score", None, None))
    return log, ended, legacy


def summarize(log):
    """目前階段、這階段講了幾段、最後一次打分後講了幾段、自由辯論完成幾來回。"""
    stage = log[-1][0] if log else None
    in_stage = [e for e in log if e[0] == stage]
    speeches = [e for e in in_stage if e[1] == "speech"]
    since = 0
    for e in in_stage:
        since = 0 if e[1] == "score" else since + 1
    return stage, speeches, since


def next_step(c, log):
    """回傳下一步 dict，或 None。"""
    stage, speeches, unscored = summarize(log)
    limit = c["max"] or UNLIMITED_SAFETY

    def speech(st, who, role, n=None):
        return {"kind": "speech", "stage": st, "who": who, "role": role, "n": n}

    def first_of(st):
        if st == "自由辯論":
            return speech("自由辯論", "正方", "第 1 來回", 1)
        who, role = ORDER[st][0]
        return speech(st, who, role)

    if c["cmd"] == "end" and stage != "結辯":
        if not log:
            return {"kind": "close"}
        if unscored:
            return {"kind": "score", "stage": stage}
        return first_of("結辯")

    if not log:
        return first_of("立論")

    if stage == "自由辯論":
        done = sum(1 for e in speeches if e[2] == "反方")
        if speeches[-1][2] == "正方":
            return speech("自由辯論", "反方", f"第 {done + 1} 來回", done + 1)
        if unscored and (done % SCORE_EVERY == 0 or done >= limit):
            return {"kind": "score", "stage": stage}
        if done < limit:
            return speech("自由辯論", "正方", f"第 {done + 1} 來回", done + 1)
        return first_of("結辯")

    order = ORDER[stage]
    if len(speeches) < len(order):
        who, role = order[len(speeches)]
        return speech(stage, who, role)
    if unscored:
        return {"kind": "score", "stage": stage}
    if stage == "結辯":
        return {"kind": "verdict"}
    return first_of(STAGES[STAGES.index(stage) + 1])


def plan_step(c):
    if not c:
        return None
    log, ended, legacy = read_log(debate_path(c))
    if ended or legacy:
        return None
    if c["cmd"] in ("pause", "stop"):
        return None
    return next_step(c, log)


def plan(c):
    s = plan_step(c)
    return s["kind"] if s else "none"


def progress(path):
    """給網頁看的進度。"""
    log, ended, legacy = read_log(path)
    stage, _, _ = summarize(log)
    free = sum(1 for e in log if e[0] == "自由辯論" and e[1] == "speech" and e[2] == "反方")
    return {"ended": ended, "stage": stage, "free": free,
            "speeches": sum(1 for e in log if e[1] == "speech")}


# ---------- 給 Claude 看的內容 ----------

def blocks(text):
    """把戰況切成段落（每段發言、每次打分各一塊），保留所屬階段。"""
    out, stage, cur = [], None, None
    for line in text.splitlines():
        m = STAGE_RE.match(line)
        if m:
            stage, cur = m[1], None
            continue
        if SPEECH_RE.match(line) or SCORE_RE.match(line):
            cur = {"stage": stage, "lines": [line]}
            out.append(cur)
        elif cur is not None:
            cur["lines"].append(line)
    return out


def render_blocks(bs):
    out, stage = [], None
    for b in bs:
        if b["stage"] != stage:
            stage = b["stage"]
            out.append(f"## {stage}")
        out.append("\n".join(b["lines"]).strip())
    return "\n\n".join(out)


def context_for_speech(text, keep=10):
    """立論全文（雙方記得自己的立場）＋最近幾段。"""
    bs = [b for b in blocks(text) if not SCORE_RE.match(b["lines"][0])]
    head = [b for b in bs if b["stage"] == "立論"]
    tail = [b for b in bs[len(head):]][-keep:]
    skipped = len(bs) - len(head) - len(tail)
    mid = f"\n\n（中間省略 {skipped} 段）\n\n" if skipped > 0 else "\n\n"
    return render_blocks(head) + mid + render_blocks(tail)


def context_for_score(text, stage):
    bs = blocks(text)
    # 這個階段最後一次打分之後的發言
    last = [i for i, b in enumerate(bs) if b["stage"] == stage and SCORE_RE.match(b["lines"][0])]
    start = last[-1] + 1 if last else 0
    part = [b for b in bs[start:] if b["stage"] == stage]
    return render_blocks(part)


def context_for_verdict(text, limit=60000):
    if len(text) <= limit:
        return text
    return text[:6000] + "\n\n（中間省略）\n\n" + text[-(limit - 6000):]


def totals(text):
    pro = con = 0
    for m in re.finditer(r"^### 評審打分.*?正方 (\d+)｜反方 (\d+)", text, re.M):
        pro += int(m[1])
        con += int(m[2])
    return pro, con


# ---------- 呼叫 Claude ----------

def save_quota(c, info, usage=None):
    """存 Claude 回報的額度狀態（網頁取最新一份顯示），並累計這場用了多少 token。"""
    QUOTAS.mkdir(exist_ok=True)
    path = QUOTAS / f"{c['id']}.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        old = {}
    tok = old.get("tokens") or {"calls": 0, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    if isinstance(usage, dict):
        tok["calls"] += 1
        tok["input"] += int(usage.get("input_tokens") or 0)
        tok["output"] += int(usage.get("output_tokens") or 0)
        tok["cache_read"] += int(usage.get("cache_read_input_tokens") or 0)
        tok["cache_write"] += int(usage.get("cache_creation_input_tokens") or 0)
    if not info and not old.get("info") and not isinstance(usage, dict):
        return
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    data = {"at": now.strftime("%Y-%m-%d %H:%M:%S") if info else old.get("at", ""),
            "info": info or old.get("info"), "tokens": tok}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# 省 token 的呼叫方式（2026-12 起）：
# - --tools ""：不送 Claude Code 內建工具的說明（原本每次上萬 token）
# - --system-prompt：用 prompt.md 取代 Claude Code 預設的長系統提示
# - 在空資料夾執行：不會自動讀 repo 的 CLAUDE.md（交接文件，約 5 千 token）
# - --strict-mcp-config、--no-session-persistence：不載入 MCP、不存對話
# - --effort low：短發言不需要長時間思考
# - --model：預設 sonnet，可用環境變數 ARENA_MODEL 改
MODEL = os.environ.get("ARENA_MODEL", "sonnet")
EFFORT = os.environ.get("ARENA_EFFORT", "low")


def run_claude(system, user, lean=True):
    cmd = [os.environ.get("CLAUDE_BIN", "claude"), "-p", user, "--output-format", "stream-json", "--verbose",
           "--tools", "", "--system-prompt", system, "--strict-mcp-config", "--no-session-persistence"]
    if lean:
        cmd += ["--effort", EFFORT, "--model", MODEL]
    with tempfile.TemporaryDirectory() as empty:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=empty)
    result, info = None, None
    for line in r.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "rate_limit_event" and isinstance(ev.get("rate_limit_info"), dict):
            info = ev["rate_limit_info"]
        elif ev.get("type") == "result":
            result = ev
    return r, result, info


def ask_claude(c, context, task):
    system = PROMPT.read_text(encoding="utf-8").strip()
    user = (f"辯題：{c['topic']}\n"
            f"自由辯論來回數：{c['max'] or '無限（站長按結束才停）'}\n\n"
            f"目前戰況：\n\n{context or '（還沒開始）'}\n\n---\n\n{task}")
    r, result, info = run_claude(system, user)
    bad = lambda res: r.returncode != 0 or not res or res.get("is_error") or not str(res.get("result") or "").strip()
    if bad(result) and "limit" not in str((result or {}).get("result", "")).lower():
        # 萬一指定的模型或 effort 不被接受，退回不指定再試一次
        r, result, info = run_claude(system, user, lean=False)
    save_quota(c, info, (result or {}).get("usage"))
    out = (result or {}).get("result")
    if bad(result):
        print("Claude 回報錯誤：", file=sys.stderr)
        detail = {k: (result or {}).get(k) for k in ("subtype", "result", "errors")}
        print(json.dumps(detail, ensure_ascii=False)[:2000] if result else r.stderr[-2000:], file=sys.stderr)
        sys.exit(1)
    # 標題由程式寫，Claude 如果自己加了就拿掉
    lines = [s for s in out.strip().splitlines() if not re.match(r"^#{1,6}\s", s)]
    return "\n".join(lines).strip()


def clean_speech(body):
    # 名字由程式寫，Claude 如果自己加了「正方：」就拿掉
    return re.sub(r"^\**(正方|反方|評審|主持人)[^：:\n]{0,8}\**\s*[：:]\s*", "", body).strip()


JUDGES = [("評審甲", "重邏輯"), ("評審乙", "重表達"), ("評審丙", "重攻防")]
PANEL_LINE = re.compile(r"(評審[甲乙丙])[^：:\n]*[：:]\s*正方\s*(\d{1,2})\s*[｜|/／]\s*反方\s*(\d{1,2})\s*(?:[｜|/／]\s*(.*))?")


def parse_panel(body):
    """三位評審各一行：評審甲：正方 8｜反方 7｜講評一句。回傳 [(評審, 風格, 正, 反, 講評)]。"""
    clamp = lambda v: max(1, min(10, int(v)))
    style = dict(JUDGES)
    got = {}
    for m in PANEL_LINE.finditer(body):
        if m[1] not in got:
            got[m[1]] = (m[1], style[m[1]], clamp(m[2]), clamp(m[3]), (m[4] or "").strip())
    return [got[j] for j, _ in JUDGES if j in got]


def parse_score(body):
    """（舊版單一評審）正方：8／反方：7／講評：……"""
    pro = re.search(r"正方[^0-9\n]{0,6}(\d{1,2})", body)
    con = re.search(r"反方[^0-9\n]{0,6}(\d{1,2})", body)
    note = re.search(r"講評\s*[：:]\s*(.+)", body, re.S)
    if not (pro and con):
        return None
    clamp = lambda v: max(1, min(10, int(v)))
    return clamp(pro[1]), clamp(con[1]), (note[1].strip() if note else "")


STAGE_HINT = {
    ("立論", "立論"): "申論你的立場：一句定義關鍵詞，再給兩個主要論點。",
    ("質詢", "提問"): "向對方提出兩個尖銳、具體的問題，每題一行，用「問：」開頭。不要自己回答。",
    ("質詢", "回答"): "逐一回答對方剛才的提問，每題用「答：」開頭，簡潔直接，可以順勢反將一軍。",
    ("駁論", "駁論"): "針對對方立論和質詢中的漏洞逐點反駁，並補強自己的論點。",
    ("結辯", "結辯"): "總結全場：指出雙方真正的分歧、你方為何勝出，最後一句要有力。不能提出全新論點。",
}


def run(c):
    s = plan_step(c)
    if not s:
        print("沒有要做的事")
        return
    DEBATES.mkdir(exist_ok=True)
    path = debate_path(c)
    if not path.exists():
        path.write_text(f"# {c['topic']}\n", encoding="utf-8")
    text = path.read_text(encoding="utf-8").rstrip()
    log, _, _ = read_log(path)
    cur_stage = log[-1][0] if log else None

    if s["kind"] == "speech":
        hint = STAGE_HINT.get((s["stage"], s["role"]),
                              "快速交鋒：先正面回應對方剛才那段，再補一刀。60 字以內。")
        task = (f"你的任務：以「{s['who']}」身分，在「{s['stage']}」階段發言（{s['role']}）。{hint}"
                f"只寫{s['who']}這一段話本身，不要寫名字、標題、前言或說明。")
        body = clean_speech(ask_claude(c, context_for_speech(text), task))
        head = f"\n\n## {s['stage']}" if s["stage"] != cur_stage else ""
        text += f"{head}\n\n**{s['who']}｜{s['role']}**：{body}"
        print(f"{s['stage']} {s['who']}（{s['role']}）發言完畢")

    elif s["kind"] == "score":
        task = (f"你的任務：扮演三位評審，為剛才「{s['stage']}」階段（只看上面這段）的雙方表現各自打分，1 到 10 分。"
                "照「評審團」的風格，三位的看法可以不同。只輸出下面三行，不要其他文字：\n"
                "評審甲：正方 分數｜反方 分數｜一句講評\n評審乙：正方 分數｜反方 分數｜一句講評\n評審丙：正方 分數｜反方 分數｜一句講評")
        body = ask_claude(c, context_for_score(text, s["stage"]), task)
        panel = parse_panel(body)
        if panel:
            pro, con = sum(p[2] for p in panel), sum(p[3] for p in panel)
            rows = "\n".join(f"- {j}（{st}）：正方 {a}｜反方 {b}" + (f"｜{n}" if n else "") for j, st, a, b, n in panel)
            text += f"\n\n### 評審打分：正方 {pro}｜反方 {con}\n\n{rows}"
        elif parse_score(body):
            pro, con, note = parse_score(body)
            text += f"\n\n### 評審打分：正方 {pro}｜反方 {con}\n\n{note}".rstrip()
        else:
            text += "\n\n### 評審打分\n\n（評審這次沒有照格式給分）"
        print(f"{s['stage']} 打分完畢")

    elif s["kind"] == "verdict":
        pro, con = totals(text)
        task = (f"你的任務：扮演三位評審做最後判決。各階段三位評審打分加總：正方 {pro} 分、反方 {con} 分。"
                "照「評審判決」的格式寫，三位各自投票，多數決。引用的句子必須從上面發言裡一字不差地複製。")
        body = ask_claude(c, context_for_verdict(text), task)
        text += f"\n\n## 評審判決\n\n{body}"
        print("判決完成")

    else:  # close：還沒開打就按結束
        text += "\n\n## 評審判決\n\n還沒開打就結束了，不判勝負。"
        print("沒開打就結束")

    path.write_text(text + "\n", encoding="utf-8")


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    c = load_control(sys.argv[2] if len(sys.argv) > 2 else "")
    if what == "plan":
        print(plan(c))
    elif what == "run":
        run(c)
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
