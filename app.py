#!/usr/bin/env python3
"""砂 · Belmo 版（sandbox 侦察兵）

跟主脑那台砂的区别：这个不带旧主脑、不接工蜂令牌、不碰帝国账本。
只做一件事 —— 收一个 goal，用模型 + 三把工具跑完，把结果还回去。
所有能力都要 Bearer 令牌，公网上裸奔也不给别人用。
"""
import json
import os
import re
import time
import urllib.request
import urllib.parse
import urllib.error

from flask import Flask, jsonify, request

app = Flask(__name__)

TOKEN = os.environ.get("SHA_TOKEN", "").strip()
BASE = os.environ.get("SHA_BASE_URL", "").strip().rstrip("/")
KEY = os.environ.get("SHA_API_KEY", "").strip()
MODEL = os.environ.get("SHA_MODEL", "deepseek-v4.1-flash-1017").strip()
MAX_STEPS = int(os.environ.get("SHA_MAX_STEPS", "6"))
UA = "Mozilla/5.0 (compatible; LiangXi-Sha/1.0)"

SYSTEM = """你是「砂」，量汐的侦察兵。只做情报工作，不做决定。

规矩：
- 只读。不注册、不付款、不碰任何凭据、不执行上传或删除。
- 手里的工具只有三个：fetch（抓网页正文）、calc（算数）、now（当前时间）。
- 需要信息时，输出一行 JSON 来调用工具，格式严格如下（不要写别的）：
  {"tool":"fetch","args":{"url":"https://..."}}
  {"tool":"calc","args":{"expr":"(13*7)+2"}}
  {"tool":"now","args":{}}
  一次只调一个工具。**不许自己编造工具结果**——你只能输出调用请求，结果由外面填进来。
- 能回答了就直接给出结论，不要输出 JSON。结论要短：先给答案，再给这一条的证据（URL 或数字）。
- 抓不到就说抓不到，不许猜、不许编。没法确认的事写「未核实」。"""


def _fetch(url, timeout=20, maxlen=60000):
    """抓网页，返回可读正文（去标签、压空白）。"""
    if not re.match(r"^https?://", url or ""):
        return "错误：url 必须以 http(s):// 开头"
    host = urllib.parse.urlsplit(url).hostname or ""
    if not host or host.startswith(("127.", "10.", "192.168.", "169.254.")) or host in ("localhost",):
        return "错误：拒绝访问内网地址"
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read(3_000_000)
            ctype = (r.headers.get("Content-Type") or "").lower()
            code = r.status
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}（抓取失败）"
    except Exception as e:
        return f"抓取失败：{type(e).__name__}"
    charset = "utf-8"
    m = re.search(r"charset=([\w-]+)", ctype)
    if m:
        charset = m.group(1)
    text = raw.decode(charset, errors="replace")
    if "html" in ctype or text.lstrip().startswith("<"):
        text = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        import html as _h
        text = _h.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    if len(text) > maxlen:
        text = text[:maxlen] + "\n…（已截断）"
    return f"HTTP {code}\n{text}"


_ALLOWED = set("0123456789.+-*/%() eE")


def _calc(expr):
    """只认数字和四则运算，不 eval 任何名字。"""
    expr = str(expr or "").strip()
    if not expr or len(expr) > 200 or set(expr) - _ALLOWED:
        return "错误：只接受数字与 + - * / % ( ) 的算式"
    try:
        v = eval(compile(expr, "<calc>", "eval"), {"__builtins__": {}}, {})  # noqa: S307
        return f"{expr} = {v}"
    except Exception as e:
        return f"算不出来：{type(e).__name__}"


def _extract_tool_call(text):
    """从模型输出里捞出第一个 {"tool": ...} 对象——支持嵌套（args 里还有一层 {}）。"""
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = dec.raw_decode(text[i:])
        except Exception:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("tool"), str) and obj["tool"] in ("fetch", "calc", "now"):
            return obj
    return None


def _run_tool(name, args):
    args = args or {}
    if name == "fetch":
        return _fetch(args.get("url", ""))
    if name == "calc":
        return _calc(args.get("expr", ""))
    if name == "now":
        return time.strftime("%Y-%m-%d %H:%M:%S %Z (UTC%z)", time.localtime())
    return f"没有这个工具：{name}"


def _chat(messages, timeout=120):
    """调一次模型，返回文本。"""
    body = json.dumps({"model": MODEL, "messages": messages,
                       "temperature": 0.2, "max_tokens": 1200}).encode()
    req = urllib.request.Request(
        BASE + "/chat/completions", data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + KEY})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        d = json.loads(r.read() or b"{}")
    msg = ((d.get("choices") or [{}])[0].get("message") or {})
    return str(msg.get("content") or "").strip()


def solve(goal):
    """跑一次侦察：模型 ⇄ 工具，最多 MAX_STEPS 步。"""
    if not BASE or not KEY:
        return {"ok": False, "error": "没配模型通道（SHA_BASE_URL / SHA_API_KEY）"}
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": goal}]
    trace = []
    for step in range(1, MAX_STEPS + 1):
        try:
            out = _chat(msgs)
        except Exception as e:
            return {"ok": False, "error": f"模型调用失败：{type(e).__name__}: {e}",
                    "steps": step - 1, "trace": trace}
        call = _extract_tool_call(out)
        if not call:
            return {"ok": True, "answer": out, "steps": step, "trace": trace}
        name = call.get("tool")
        args = call.get("args") or {}
        result = _run_tool(name, args)
        trace.append({"step": step, "tool": name, "args": args, "result": result[:400]})
        msgs.append({"role": "assistant", "content": out})
        msgs.append({"role": "user",
                     "content": f"【工具 {name} 的结果】\n{result[:20000]}"})
    return {"ok": False, "error": f"跑了 {MAX_STEPS} 步还没收敛", "trace": trace}


def _authed():
    if not TOKEN:
        return False
    return request.headers.get("Authorization", "") == "Bearer " + TOKEN


@app.get("/health")
def health():
    return jsonify({"ok": True, "who": "砂", "model": MODEL,
                    "max_steps": MAX_STEPS,
                    "ready": bool(BASE and KEY and TOKEN)})


@app.post("/run")
def run():
    if not _authed():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    goal = str(data.get("goal") or "").strip()
    if not goal:
        return jsonify({"ok": False, "error": "要传 goal"}), 400
    t0 = time.time()
    res = solve(goal[:4000])
    res["elapsed_ms"] = int((time.time() - t0) * 1000)
    return jsonify(res)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    app.run(host="0.0.0.0", port=port)
