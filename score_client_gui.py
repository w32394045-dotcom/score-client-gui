#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
score_client 勾连器（GUI 版）

用途
    把「现成的 score_client.py」当作普通模块加载进来，复用它自己的服务器地址、
    协议、token 等全部配置，然后用任意「姓名 + 分数」调用它的提交函数，
    用来检查成绩上报链路（教师端）是否只是被动接收、有没有二次校验。

    —— 不修改、不替换 score_client.py，也不需要它的源码。

使用步骤
    1. 在「模块配置」里选中 score_client.py（或它所在文件夹），点「加载模块」；
       加载失败会显示原因，但不影响界面其他功能。
    2. 函数名默认 submit_score，找不到时会自动探测别名（upload_score/send_score…）。
    3. 选「单次 / 批量 / 压测」页，填姓名与分数（分数可以是任意数字）。
    4. 点「开始提交」，日志区逐条显示每次调用的结果。

    手头暂时没有 score_client.py 时，勾选「模拟模式」即可先把界面和流程走通；
    勾选「只打印不提交」则只显示将要发起的调用，不实际发送。

运行环境
    Python 3.6+，仅标准库（tkinter），无需安装第三方包。

注意
    仅用于自有服务器 / 已授权环境的测试，不要用于伪造真实成绩。
"""

import importlib.util
import inspect
import json
import os
import random
import subprocess
import sys
import threading
import time
import traceback
from queue import Empty, Queue

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# ============================================================
#  常量与配色
# ============================================================
APP_TITLE = "score_client 勾连器 · 成绩上报测试工具"
APP_SUB = "把现成的 score_client.py 当模块加载，用任意「姓名 + 分数」调用它的提交函数"
APP_NOTE = "仅用于自有服务器 / 已授权环境的链路测试，请勿用于伪造真实成绩"

MAX_TASKS = 20000          # 一次最多生成的提交条数
SIM_DELAY = 0.15           # 模拟模式每条耗时（秒）

C_BG = "#eef2f7"
C_CARD = "#ffffff"
C_HEADER = "#1e2f3e"
C_ACCENT = "#2c7ab1"
C_ACCENT_D = "#1f557c"
C_TEXT = "#1e2f3c"
C_MUTED = "#5f6c7a"
C_GREEN = "#1f8a4c"
C_GREEN_D = "#16713d"
C_RED = "#c7362b"
C_RED_D = "#a02a20"
C_DIVIDER = "#dbe4ee"

F_TITLE = ("Microsoft YaHei", 16, "bold")
F_SUB = ("Microsoft YaHei", 10)
FONT = ("Microsoft YaHei", 10)
FONT_B = ("Microsoft YaHei", 10, "bold")
FONT_S = ("Microsoft YaHei", 9)
FONT_MONO = ("Consolas", 9)

LOG_BG = "#0f1720"
LOG_FG = "#d8e2ec"
TAG_COLORS = {
    "ok": "#5ddc7a",
    "err": "#ff8a80",
    "warn": "#ffd166",
    "info": "#8ab4d8",
    "ts": "#5f7488",
}


# ============================================================
#  纯函数：路径解析 / 模块加载 / 函数探测 / 调用自适应 / 参数解析
#   （独立出来便于不启动 GUI 直接测试）
# ============================================================
def resolve_client_path(raw):
    """把用户输入（文件或文件夹）规范成 score_client.py 的绝对路径。

    返回 (path, error)；成功时 error 为 None。
    """
    raw = (raw or "").strip().strip('"').strip("'")
    if not raw:
        return None, "请先填写 score_client.py 的路径（或它所在的文件夹）"
    p = os.path.abspath(os.path.expanduser(raw))
    if os.path.isdir(p):
        cand = os.path.join(p, "score_client.py")
        if not os.path.isfile(cand):
            return None, "该文件夹下没有 score_client.py：\n%s" % p
        return cand, None
    if not os.path.isfile(p):
        return None, "路径不存在：\n%s" % p
    return p, None


def find_default_client():
    """在常见位置自动找 score_client.py，找不到返回 None。"""
    candidates = []
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        candidates.append(os.path.join(here, "score_client.py"))
    except Exception:
        pass
    try:
        candidates.append(os.path.join(os.getcwd(), "score_client.py"))
    except Exception:
        pass
    try:
        home = os.path.expanduser("~")
        candidates.append(os.path.join(home, "Documents", "score_client.py"))
        candidates.append(os.path.join(home, "Desktop", "score_client.py"))
    except Exception:
        pass
    seen = set()
    for path in candidates:
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)
        try:
            if os.path.isfile(path):
                return os.path.abspath(path)
        except Exception:
            continue
    return None


def load_module_from_file(path):
    """按文件路径加载模块（不依赖 sys.path 里是否已有同名模块）。"""
    folder = os.path.dirname(os.path.abspath(path))
    if folder and folder not in sys.path:
        sys.path.insert(0, folder)          # 让模块能 import 同目录的兄弟文件
    mod_name = "score_client"
    sys.modules.pop(mod_name, None)         # 允许重复加载 / 换路径
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError("无法为 %s 创建导入 spec" % path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)            # 模块顶层若连服务器，异常会抛到这里
    return mod


def pick_submit_function(mod, preferred="submit_score"):
    """挑出模块里的提交函数。

    返回 (name, fn) 或 (None, 候选函数名列表)。
    """
    names = []
    if preferred and preferred.strip():
        names.append(preferred.strip())
    names += ["submit_score", "upload_score", "send_score", "submit", "upload"]
    seen = set()
    for n in names:
        if not n or n in seen:
            continue
        seen.add(n)
        fn = getattr(mod, n, None)
        if callable(fn):
            return n, fn

    candidates = []
    for n in dir(mod):
        if n.startswith("_"):
            continue
        try:
            v = getattr(mod, n)
        except Exception:
            continue
        if callable(v) and not inspect.isclass(v):
            candidates.append(n)

    for n in candidates:
        if any(k in n.lower() for k in ("score", "submit", "upload", "send")):
            return n, getattr(mod, n)
    if len(candidates) == 1:
        return candidates[0], getattr(mod, candidates[0])
    return None, candidates


def invoke(fn, fn_name, name, score):
    """调用提交函数，返回 (调用描述, 返回值)。

    优先按原程序的约定 fn(name, score) 调用；若签名不同，再按参数名/关键字
    换一种传法重试。
    """
    try:
        result = fn(name, score)
        return "%s(name, score)" % fn_name, result
    except TypeError as first_err:
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            raise first_err
        params = list(sig.parameters.values())
        pos = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        has_var_kw = any(p.kind == p.VAR_KEYWORD for p in params)

        # 只接收一个位置参数：靠参数名判断是姓名还是分数
        if len(pos) == 1:
            low = pos[0].name.lower()
            if any(k in low for k in ("score", "point", "mark", "grade", "total")):
                return "%s(score)" % fn_name, fn(score)
            return "%s(name)" % fn_name, fn(name)

        # 不接收位置参数，只收 **kwargs
        if not pos and has_var_kw:
            return "%s(name=..., score=...)" % fn_name, fn(name=name, score=score)

        # 参数名不同（如 student_name / total_score）：按名字映射成关键字调用
        kwargs = {}
        for p in params:
            n = p.name.lower()
            if any(k in n for k in ("score", "point", "mark", "grade", "total")):
                kwargs[p.name] = score
            elif any(k in n for k in ("name", "user", "stu", "id")):
                kwargs[p.name] = name
        if kwargs:
            try:
                return "%s(**kwargs)" % fn_name, fn(**kwargs)
            except TypeError:
                pass
        raise first_err


def normalize_result(result):
    """把模块返回值规范成 (ok, msg)。原程序约定返回 {"ok":bool,"msg":str}。"""
    if isinstance(result, dict):
        ok = bool(result.get("ok"))
        msg = result.get("msg") or result.get("message") or ("成功" if ok else "失败")
        return ok, str(msg)
    if isinstance(result, tuple) and len(result) == 2:
        return bool(result[0]), str(result[1])
    if isinstance(result, bool):
        return result, "成功" if result else "失败"
    if result is None:
        return False, "返回 None（可能没有真正提交）"
    return bool(result), repr(result)


def parse_score_text(s):
    """解析分数：整数优先，其次小数，其余报错。返回 int 或 float。"""
    s = str(s if s is not None else "").strip()
    if not s:
        raise ValueError("分数为空")
    try:
        return int(s)
    except ValueError:
        pass
    try:
        f = float(s)
    except ValueError:
        raise ValueError("分数必须是数字：%r" % s)
    return int(f) if float(f).is_integer() else f


def parse_names_block(text):
    """解析批量名单文本。

    每行一个学生，支持：
        张三
        张三,100
        张三，95.5
        张三<Tab>100
    返回 [(name, score_or_None), ...]
    """
    rows = []
    for line_no, line in enumerate((text or "").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, score = line, None
        for sep in ("\t", ",", "，"):
            if sep in line:
                left, right = line.split(sep, 1)
                name = left.strip()
                right = right.strip()
                if right:
                    try:
                        score = parse_score_text(right)
                    except ValueError:
                        raise ValueError("第 %d 行分数无法识别：%s" % (line_no, right))
                break
        if name:
            rows.append((name, score))
    return rows


def mock_submit(name, score):
    """模拟模式用：不联网，固定返回成功。"""
    time.sleep(SIM_DELAY)
    return {"ok": True, "msg": "模拟成功（未联网）"}


# ============================================================
#  连接级网络监测（只读，不需要管理员）
#  原理：每 0.5 秒给本进程的 TCP/UDP 连接表拍快照并做 diff，
#        新增/状态变化就是"数据到底有没有真的发出去"的证据。
# ============================================================
MONITOR_INTERVAL = 0.5
NET_STATE_OK = ("ESTABLISHED", "TIME_WAIT")   # 出现这些状态说明对端有回应


def console_text(raw):
    """netstat 输出按系统代码页解码（中文 Windows 为 GBK）。"""
    for enc in ("gbk", "utf-8", "mbcs"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return (raw or b"").decode("utf-8", "replace")


def netstat_text(timeout=6.0):
    """执行 netstat -ano，返回解码后的文本。"""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(["netstat", "-ano"], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=timeout, creationflags=flags)
    return console_text(r.stdout or b"")


def split_endpoint(text):
    """'127.0.0.1:5000' / '[::1]:80' / '*:*' → (host, port)。"""
    s = (text or "").strip()
    if not s or s in ("*:*", "*"):
        return "*", 0
    if s.startswith("["):
        end = s.find("]")
        if end > 0:
            tail = s[end + 1:].lstrip(":")
            return s[1:end], int(tail) if tail.isdigit() else 0
    if ":" in s:
        host, port = s.rsplit(":", 1)
        return host, int(port) if port.isdigit() else 0
    return s, 0


def parse_netstat(text, pid=None, include_all=False):
    """解析 netstat 文本 → {(proto, laddr, lport, raddr, rport): state}。"""
    conns = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        proto = parts[0].upper()
        if proto == "TCP":
            if len(parts) < 5:
                continue
            local, remote, state, pid_s = parts[1], parts[2], parts[3], parts[4]
        elif proto == "UDP":
            local, remote, pid_s, state = parts[1], parts[2], parts[3], "UDP"
        else:
            continue
        try:
            owner = int(pid_s)
        except ValueError:
            continue
        if not include_all and pid is not None and owner != pid:
            continue
        lh, lp = split_endpoint(local)
        rh, rp = split_endpoint(remote)
        conns[(proto, lh, lp, rh, rp)] = state
    return conns


def snapshot_conns(pid=None, include_all=False):
    """拍一次连接快照（读 netstat，普通权限即可）。"""
    return parse_netstat(netstat_text(), pid=pid, include_all=include_all)


def diff_conns(prev, cur):
    """对比两次快照 → [(kind, key, old_state, new_state)]，kind: new/changed/gone。"""
    events = []
    for key, state in cur.items():
        old = prev.get(key)
        if old is None:
            events.append(("new", key, None, state))
        elif old != state:
            events.append(("changed", key, old, state))
    for key, state in prev.items():
        if key not in cur:
            events.append(("gone", key, state, None))
    return events


def is_remote_peer(key):
    """是否是真正连到了对端（排除监听、0.0.0.0:0、*:*）。"""
    proto, lh, lp, rh, rp = key
    return rp != 0 and rh not in ("*", "", "0.0.0.0", "::")


# ============================================================
#  集成模式：不 import、不 hook，直接把 score_client.py 当命令行程序跑
#  score_client.py 自带 `python score_client.py 姓名 分数` 入口，
#  stdout 输出一行 JSON，集成模式解析这行 JSON 得到结果。
# ============================================================
CLI_TIMEOUT = 20.0        # 单个子进程最长等待（秒）
CLI_EXTRA_ARGS = []       # 需要额外参数时可在这里加


def run_client_cli(client_path, name, score, timeout=None):
    """子进程运行 score_client.py 的命令行模式，返回它输出的 JSON 字典。

    不修改、不 import 目标文件，目标进程崩溃/挂死都不会影响本程序。
    """
    timeout = CLI_TIMEOUT if timeout is None else timeout
    cmd = [sys.executable, client_path, str(name), str(score)] + list(CLI_EXTRA_ARGS)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return {"ok": False, "msg": "集成模式超时：%.0f 秒内子进程没有返回" % timeout,
                "error": "timeout"}
    except Exception as e:
        return {"ok": False, "msg": "集成模式启动失败：%s: %s" % (type(e).__name__, e),
                "error": "spawn_failed"}

    out = console_text(proc.stdout or b"").strip()
    err = console_text(proc.stderr or b"").strip()
    line = ""
    for part in reversed(out.splitlines()):
        if part.strip():
            line = part.strip()
            break
    if not line:
        msg = "集成模式：子进程无输出（退出码 %s）" % proc.returncode
        if err:
            msg += "；stderr：" + err[-300:]
        return {"ok": False, "msg": msg, "error": "no_output"}
    try:
        data = json.loads(line)
    except Exception:
        return {"ok": False, "msg": "集成模式：输出不是 JSON：%r" % line[:200],
                "error": "bad_reply"}
    if not isinstance(data, dict):
        return {"ok": False, "msg": "集成模式：输出不是 JSON 对象：%r" % (data,),
                "error": "bad_reply"}
    return data


# ============================================================
#  GUI
# ============================================================
class App:
    def __init__(self, root):
        self.root = root
        self.mod = None
        self.fn = None
        self.fn_name = None
        self.q = Queue()
        self.stop_evt = threading.Event()
        self.worker = None
        self.loading = False
        self.stats = {"ok": 0, "fail": 0, "skip": 0}

        # 运行模式开关
        self.var_integration = tk.BooleanVar(value=False)   # 集成模式：子进程直跑，不 import

        # 网络监测（连接级）状态
        self.var_net_all = tk.BooleanVar(value=False)     # 包含所有进程
        self.var_net_auto = tk.BooleanVar(value=False)    # 提交时自动监测
        self._mon_stop = threading.Event()
        self._mon_thread = None
        self._mon_auto = False
        self._mon_include_all = False
        self._mon_session = 0
        self._mon_sample = threading.Event()
        self._net_panel = None
        self._net_text = None
        self._net_endpoints = set()

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll)

    # ---------------- 界面搭建 ----------------
    @staticmethod
    def _mk_btn(parent, text, cmd, kind="light"):
        palette = {
            "light": ("#e7eef5", "#d5e3ef", C_ACCENT_D),
            "accent": (C_ACCENT, C_ACCENT_D, "white"),
            "green": (C_GREEN, C_GREEN_D, "white"),
            "red": (C_RED, C_RED_D, "white"),
            "gray": (C_MUTED, "#3e4a58", "white"),
        }
        bg, active, fg = palette.get(kind, palette["light"])
        return tk.Button(parent, text=text, command=cmd, bd=0, relief="flat",
                         bg=bg, fg=fg, activebackground=active, activeforeground=fg,
                         font=FONT_B, cursor="hand2", padx=14, pady=5,
                         highlightthickness=0)

    @staticmethod
    def _mk_entry(parent, textvariable, width=24):
        return tk.Entry(parent, textvariable=textvariable, width=width, font=FONT,
                        bg="white", fg=C_TEXT, relief="flat",
                        highlightbackground="#cbd5e1", highlightcolor=C_ACCENT,
                        highlightthickness=1)

    def _build_ui(self):
        root = self.root
        root.title(APP_TITLE)
        root.configure(bg=C_BG)
        root.minsize(900, 660)

        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TNotebook", background=C_BG, borderwidth=0)

        # ---- 顶部标题 ----
        header = tk.Frame(root, bg=C_HEADER)
        header.pack(fill="x")
        tk.Label(header, text="◆  " + APP_TITLE, bg=C_HEADER, fg="white",
                 font=F_TITLE).pack(pady=(8, 0))
        tk.Label(header, text=APP_SUB, bg=C_HEADER, fg="#cfe0ee",
                 font=F_SUB).pack(pady=(2, 6))
        tk.Frame(header, bg=C_ACCENT, height=3).pack(fill="x")

        body = tk.Frame(root, bg=C_BG, padx=14, pady=8)
        body.pack(fill="both", expand=True)

        # ---- 模块配置卡片 ----
        card = tk.Frame(body, bg=C_CARD, padx=12, pady=8,
                        highlightbackground=C_DIVIDER, highlightthickness=1)
        card.pack(fill="x")

        r1 = tk.Frame(card, bg=C_CARD)
        r1.pack(fill="x")
        tk.Label(r1, text="score_client.py：", bg=C_CARD, fg=C_TEXT,
                 font=FONT_B).pack(side="left")
        self.var_path = tk.StringVar()
        default_client = find_default_client()
        if default_client:
            self.var_path.set(default_client)
        self._mk_entry(r1, self.var_path, width=30).pack(
            side="left", fill="x", expand=True, padx=(0, 8), ipady=4)
        self._mk_btn(r1, "浏览文件", self._pick_file).pack(side="left", padx=3)
        self._mk_btn(r1, "浏览文件夹", self._pick_dir).pack(side="left", padx=3)

        r2 = tk.Frame(card, bg=C_CARD)
        r2.pack(fill="x", pady=(6, 0))
        tk.Label(r2, text="函数名：", bg=C_CARD, fg=C_TEXT, font=FONT_B).pack(side="left")
        self.var_func = tk.StringVar(value="submit_score")
        self._mk_entry(r2, self.var_func, width=16).pack(side="left", ipady=4)
        self.btn_load = self._mk_btn(r2, "加载模块", self._on_load, "accent")
        self.btn_load.pack(side="left", padx=(10, 0))

        r3 = tk.Frame(card, bg=C_CARD)
        r3.pack(fill="x", pady=(6, 0))
        self.var_sim = tk.BooleanVar(value=False)
        tk.Checkbutton(r3, text="模拟模式（不需要模块）", variable=self.var_sim,
                       bg=C_CARD, fg=C_TEXT, font=FONT, activebackground=C_CARD,
                       selectcolor="white", cursor="hand2").pack(side="left")
        self.var_dry = tk.BooleanVar(value=False)
        tk.Checkbutton(r3, text="只打印不提交", variable=self.var_dry,
                       bg=C_CARD, fg=C_TEXT, font=FONT, activebackground=C_CARD,
                       selectcolor="white", cursor="hand2").pack(side="left", padx=(12, 0))
        tk.Checkbutton(r3, text="集成模式（子进程直跑，不 import）",
                       variable=self.var_integration,
                       bg=C_CARD, fg=C_TEXT, font=FONT, activebackground=C_CARD,
                       selectcolor="white", cursor="hand2").pack(side="left", padx=(12, 0))

        self.lbl_mod = tk.Label(card, text="模块状态：未加载", bg=C_CARD, fg=C_MUTED,
                                font=FONT_S, anchor="w")
        self.lbl_mod.pack(fill="x", pady=(4, 0))
        tk.Label(card, text="路径可填 .py 文件，也可填它所在文件夹；集成模式直接跑该文件，"
                            "不加载模块；加载失败不影响模拟模式。",
                 bg=C_CARD, fg=C_MUTED, font=FONT_S, anchor="w").pack(fill="x")

        # ---- 底部说明与操作条（先占住底部，窗口再小按钮也不会被挤出可视区） ----
        tk.Label(body, text=APP_NOTE, bg=C_BG, fg=C_MUTED, font=FONT_S).pack(
            side="bottom", fill="x", pady=(4, 0))

        bar = tk.Frame(body, bg=C_BG)
        bar.pack(side="bottom", fill="x", pady=(8, 0))
        self.btn_start = self._mk_btn(bar, "▶  开始提交", self._on_start, "green")
        self.btn_start.pack(side="left", padx=(0, 8))
        self.btn_stop = self._mk_btn(bar, "■  停止", self._on_stop, "red")
        self.btn_stop.pack(side="left", padx=(0, 8))
        self.btn_stop.config(state="disabled")
        self._mk_btn(bar, "网络监测", self._open_net_panel, "light").pack(
            side="left", padx=(0, 8))
        self._mk_btn(bar, "清空日志", self._clear_log, "light").pack(side="left")

        right = tk.Frame(bar, bg=C_BG)
        right.pack(side="right")
        tk.Checkbutton(right, text="提交时监测", variable=self.var_net_auto,
                       bg=C_BG, fg=C_MUTED, font=FONT_S, activebackground=C_BG,
                       selectcolor="white", cursor="hand2").pack(side="left", padx=(0, 14))
        tk.Label(right, text="每条间隔(秒)：", bg=C_BG, fg=C_MUTED,
                 font=FONT_S).pack(side="left")
        self.var_delay = tk.StringVar(value="0.3")
        self._mk_entry(right, self.var_delay, width=6).pack(side="left", ipady=3,
                                                             padx=(6, 0))

        # ---- 中部：左 = 三个模式页，右 = 运行日志 ----
        mid = tk.Frame(body, bg=C_BG)
        mid.pack(fill="both", expand=True, pady=(8, 0))
        mid.grid_rowconfigure(0, weight=1)
        mid.grid_columnconfigure(0, weight=3)
        mid.grid_columnconfigure(1, weight=2)

        self.notebook = ttk.Notebook(mid)
        self.notebook.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self.tab_single = tk.Frame(self.notebook, bg=C_CARD, padx=14, pady=10)
        self.tab_batch = tk.Frame(self.notebook, bg=C_CARD, padx=14, pady=10)
        self.tab_loop = tk.Frame(self.notebook, bg=C_CARD, padx=14, pady=10)
        self.notebook.add(self.tab_single, text="   单次提交   ")
        self.notebook.add(self.tab_batch, text="   批量提交   ")
        self.notebook.add(self.tab_loop, text="   压测循环   ")

        self._build_tab_single()
        self._build_tab_batch()
        self._build_tab_loop()

        # ---- 运行日志（右侧，占满中部高度） ----
        log_card = tk.Frame(mid, bg=C_CARD, padx=10, pady=8,
                            highlightbackground=C_DIVIDER, highlightthickness=1)
        log_card.grid(row=0, column=1, sticky="nsew")
        top = tk.Frame(log_card, bg=C_CARD)
        top.pack(fill="x")
        tk.Label(top, text="运行日志", bg=C_CARD, fg=C_TEXT, font=FONT_B).pack(side="left")
        self.lbl_stat = tk.Label(top, text="总计 0 · 成功 0 · 失败 0",
                                 bg=C_CARD, fg=C_MUTED, font=FONT_S)
        self.lbl_stat.pack(side="right")

        wrap = tk.Frame(log_card, bg=C_CARD)
        wrap.pack(fill="both", expand=True, pady=(6, 0))
        self.txt_log = tk.Text(wrap, height=6, width=30, font=FONT_MONO, bg=LOG_BG,
                               fg=LOG_FG, bd=0, relief="flat", padx=8, pady=6,
                               wrap="word", state="disabled")
        sb = tk.Scrollbar(wrap, orient="vertical", command=self.txt_log.yview, width=14,
                          bg=C_ACCENT, troughcolor="#dce6f0", activebackground=C_ACCENT_D,
                          relief="flat", bd=0, highlightthickness=0)
        self.txt_log.configure(yscrollcommand=sb.set)
        self.txt_log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        for tag, color in TAG_COLORS.items():
            self.txt_log.tag_configure(tag, foreground=color)

    def _build_tab_single(self):
        t = self.tab_single
        tk.Label(t, text="姓名", bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=0, column=0, sticky="w")
        self.var_name = tk.StringVar(value="测试张三")
        self._mk_entry(t, self.var_name, width=26).grid(row=1, column=0, sticky="w", ipady=5)
        tk.Label(t, text="分数", bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=0, column=1, sticky="w", padx=(24, 0))
        self.var_score = tk.StringVar(value="100")
        self._mk_entry(t, self.var_score, width=12).grid(
            row=1, column=1, sticky="w", padx=(24, 0), ipady=5)
        tk.Label(t, text="分数可填 0~999 的任意数字，也支持小数（如 99.5）。",
                 bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
        t.grid_columnconfigure(2, weight=1)

    def _build_tab_batch(self):
        t = self.tab_batch
        tk.Label(t, text="每行一个学生，可写「姓名,分数」；不写则用统一分数。",
                 bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=0, column=0, columnspan=3, sticky="w")
        box = tk.Frame(t, bg=C_CARD)
        box.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        self.txt_names = tk.Text(box, height=4, width=30, font=FONT_MONO, bg="white", fg=C_TEXT,
                                 relief="flat", bd=0, padx=8, pady=6,
                                 highlightbackground="#cbd5e1", highlightcolor=C_ACCENT,
                                 highlightthickness=1)
        sb = tk.Scrollbar(box, orient="vertical", command=self.txt_names.yview, width=12)
        self.txt_names.configure(yscrollcommand=sb.set)
        self.txt_names.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.txt_names.insert("1.0", "测试张三,100\n测试李四，95\n测试王五\n")

        self._mk_btn(t, "载入名单文件…", self._load_names_file).grid(
            row=2, column=0, sticky="w", pady=(8, 0))
        tk.Label(t, text="统一分数", bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=2, column=1, sticky="e", padx=(0, 6), pady=(8, 0))
        self.var_batch_score = tk.StringVar(value="88")
        self._mk_entry(t, self.var_batch_score, width=10).grid(
            row=2, column=2, sticky="w", pady=(8, 0), ipady=4)
        t.grid_columnconfigure(1, weight=1)
        t.grid_columnconfigure(2, weight=0)

    def _build_tab_loop(self):
        t = self.tab_loop
        tk.Label(t, text="姓名前缀", bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=0, column=0, sticky="w")
        self.var_loop_name = tk.StringVar(value="压测")
        self._mk_entry(t, self.var_loop_name, width=14).grid(
            row=1, column=0, sticky="w", ipady=5)
        tk.Label(t, text="次数", bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=0, column=1, sticky="w", padx=(20, 0))
        self.var_loop_count = tk.StringVar(value="20")
        self._mk_entry(t, self.var_loop_count, width=8).grid(
            row=1, column=1, sticky="w", padx=(20, 0), ipady=5)
        t.grid_columnconfigure(2, weight=1)

        tk.Label(t, text="随机分数区间", bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=2, column=0, sticky="w", pady=(10, 0))
        tk.Label(t, text="下限", bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=2, column=1, sticky="e", padx=(20, 6), pady=(10, 0))
        self.var_loop_min = tk.StringVar(value="0")
        self._mk_entry(t, self.var_loop_min, width=6).grid(
            row=2, column=2, sticky="w", pady=(10, 0), ipady=4)
        tk.Label(t, text="上限", bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=2, column=3, sticky="e", padx=(14, 6), pady=(10, 0))
        self.var_loop_max = tk.StringVar(value="100")
        self._mk_entry(t, self.var_loop_max, width=6).grid(
            row=2, column=4, sticky="w", pady=(10, 0), ipady=4)

        tk.Label(t, text="分数随机；姓名 = 前缀 + 三位序号。",
                 bg=C_CARD, fg=C_MUTED, font=FONT_S).grid(
            row=3, column=0, columnspan=5, sticky="w", pady=(8, 0))
        t.grid_columnconfigure(5, weight=1)

    # ---------------- 交互：选路径 ----------------
    def _pick_file(self):
        p = filedialog.askopenfilename(
            title="选择 score_client.py",
            filetypes=[("Python 文件", "*.py"), ("所有文件", "*.*")])
        if p:
            self.var_path.set(p)

    def _pick_dir(self):
        p = filedialog.askdirectory(title="选择 score_client.py 所在文件夹")
        if p:
            self.var_path.set(p)

    def _load_names_file(self):
        p = filedialog.askopenfilename(
            title="选择名单文件", filetypes=[("文本文件", "*.txt *.csv"), ("所有文件", "*.*")])
        if not p:
            return
        text = None
        for enc in ("utf-8", "utf-8-sig", "gbk"):
            try:
                with open(p, "r", encoding=enc) as f:
                    text = f.read()
                break
            except UnicodeDecodeError:
                continue
            except Exception as e:
                messagebox.showerror("读取失败", "无法读取名单文件：%s" % e)
                return
        if text is None:
            messagebox.showerror("读取失败", "无法识别文件编码（试过 utf-8 / gbk）")
            return
        self.txt_names.delete("1.0", "end")
        self.txt_names.insert("1.0", text)
        self._log_text("已载入名单文件：%s（%d 行）" % (p, len(parse_names_block_safe(text))), "info")

    # ---------------- 加载模块 ----------------
    def _on_load(self):
        if self.loading:
            return
        self.loading = True
        self.btn_load.config(state="disabled")
        self.lbl_mod.config(text="模块状态：正在加载…", fg=C_MUTED)
        raw = self.var_path.get()
        func = self.var_func.get()
        threading.Thread(target=self._load_worker, args=(raw, func), daemon=True).start()

    def _load_worker(self, raw, func_name):
        try:
            path, err = resolve_client_path(raw)
            if err:
                raise RuntimeError(err)
            mod = load_module_from_file(path)
            name, fn = pick_submit_function(mod, func_name)
            if not callable(fn):
                available = fn if isinstance(fn, list) else []
                raise RuntimeError("模块里找不到可调用的提交函数。可用函数：%s"
                                   % (", ".join(available) or "无"))
            self.q.put(("loaded", mod, name, fn, None))
        except Exception as e:
            detail = "%s: %s" % (type(e).__name__, e)
            self.q.put(("loaded", None, None, None,
                        detail + "\n" + traceback.format_exc(limit=3)))

    def _on_loaded(self, mod, name, fn, err):
        self.loading = False
        self.btn_load.config(state="normal")
        if err:
            self.mod = self.fn = self.fn_name = None
            first = (err or "").splitlines()[0]
            self.lbl_mod.config(text="模块状态：加载失败 —— " + first, fg=C_RED)
            self._log_text("加载失败：\n" + err, "err")
            messagebox.showerror("加载失败", err)
            return
        self.mod, self.fn, self.fn_name = mod, fn, name
        path = getattr(mod, "__file__", "?")
        self.lbl_mod.config(text="模块状态：已加载 → %s()（%s）" % (name, path), fg=C_GREEN)
        self._log_text("已加载模块 %s\n提交函数：%s()" % (path, name), "ok")

    # ---------------- 网络监测：面板与开关 ----------------
    def _open_net_panel(self):
        dlg = self._net_panel
        if dlg is not None and dlg.winfo_exists():
            dlg.lift()
            return
        dlg = tk.Toplevel(self.root)
        self._net_panel = dlg
        dlg.title("网络监测（连接级 · 普通权限）")
        dlg.configure(bg=C_CARD)
        dlg.geometry("860x560")
        dlg.minsize(700, 460)
        dlg.transient(self.root)
        dlg.grid_rowconfigure(2, weight=1)
        dlg.grid_columnconfigure(0, weight=1)

        head = tk.Frame(dlg, bg=C_CARD, padx=12, pady=10)
        head.grid(row=0, column=0, sticky="ew")
        self._net_btn_start = self._mk_btn(head, "开始监测", self._on_net_start, "green")
        self._net_btn_start.pack(side="left")
        self._net_btn_stop = self._mk_btn(head, "停止监测", self._on_net_stop, "red")
        self._net_btn_stop.pack(side="left", padx=(8, 0))
        self._net_btn_stop.config(state="disabled")
        self._mk_btn(head, "清空", self._on_net_clear, "light").pack(side="left",
                                                                     padx=(8, 0))
        tk.Checkbutton(head, text="包含所有进程", variable=self.var_net_all,
                       bg=C_CARD, fg=C_TEXT, font=FONT, activebackground=C_CARD,
                       selectcolor="white", cursor="hand2").pack(side="left",
                                                                  padx=(14, 0))
        self._net_status_lbl = tk.Label(head, text="未监测", bg=C_CARD, fg=C_MUTED,
                                        font=FONT_S)
        self._net_status_lbl.pack(side="right")

        tk.Label(dlg, text="只读采集本机连接表：出现 ESTABLISHED / TIME_WAIT 的新连接，"
                           "就说明数据确实发出、对方也回了。",
                 bg=C_CARD, fg=C_MUTED, font=FONT_S, anchor="w", justify="left",
                 wraplength=820).grid(row=1, column=0, sticky="w", padx=12)

        wrap = tk.Frame(dlg, bg=C_CARD, padx=12, pady=8)
        wrap.grid(row=2, column=0, sticky="nsew")
        self._net_text = tk.Text(wrap, height=14, font=FONT_MONO, bg=LOG_BG, fg=LOG_FG,
                                 bd=0, relief="flat", padx=8, pady=6, wrap="word",
                                 state="disabled")
        sb = tk.Scrollbar(wrap, orient="vertical", command=self._net_text.yview,
                          width=14, bg=C_ACCENT, troughcolor="#dce6f0",
                          activebackground=C_ACCENT_D, relief="flat", bd=0,
                          highlightthickness=0)
        self._net_text.configure(yscrollcommand=sb.set)
        self._net_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        for tag, color in TAG_COLORS.items():
            self._net_text.tag_configure(tag, foreground=color)

        self._net_summary_lbl = tk.Label(dlg, text="", bg=C_CARD, fg=C_TEXT,
                                         font=FONT_S, anchor="w")
        self._net_summary_lbl.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 10))

        dlg.protocol("WM_DELETE_WINDOW", self._on_net_panel_close)
        self._net_append("面板已打开。点「开始监测」，然后在主界面提交，"
                         "这里会实时显示连接变化。")

    def _on_net_panel_close(self):
        self._stop_net_monitor()
        dlg = self._net_panel
        self._net_panel = None
        self._net_text = None
        if dlg is not None:
            try:
                dlg.destroy()
            except Exception:
                pass

    def _on_net_start(self):
        self._start_net_monitor(include_all=bool(self.var_net_all.get()))

    def _on_net_stop(self):
        self._stop_net_monitor()

    def _on_net_clear(self):
        self._net_endpoints = set()
        self._net_append("—— 已清空 ——")
        self._net_summary("")

    def _start_net_monitor(self, include_all=False, auto=False):
        thread = self._mon_thread
        if thread is not None and thread.is_alive():
            if (not self._mon_stop.is_set()) and self._mon_include_all == include_all:
                self._mon_auto = self._mon_auto or auto
                return False
            # 旧监测正在停止、或范围不同（集成模式要看子进程）：等它退干净再重开
            self._mon_stop.set()
            try:
                thread.join(timeout=2.5)
            except Exception:
                pass
            if thread.is_alive():
                self._mon_auto = self._mon_auto or auto
                self._log_text("已有网络监测在运行（%s），本次沿用"
                               % ("全部进程" if self._mon_include_all else "仅本进程"), "warn")
                return False
        self._mon_auto = auto
        self._mon_include_all = include_all
        self._mon_session += 1
        session = self._mon_session
        self._net_endpoints = set()
        self._mon_stop.clear()
        self._mon_sample.clear()
        self._mon_thread = threading.Thread(target=self._monitor_worker,
                                            args=(include_all, os.getpid(), session),
                                            daemon=True)
        self._mon_thread.start()
        self._net_panel_status("监测中…", C_GREEN)
        self._set_net_buttons(True)
        self._log_text("网络监测已启动（%s，每 %.1f 秒采样一次）"
                       % ("全部进程" if include_all else "仅本进程", MONITOR_INTERVAL),
                       "info")
        return True

    def _stop_net_monitor(self):
        if self._mon_thread is None or not self._mon_thread.is_alive():
            self._net_panel_status("未监测", C_MUTED)
            self._set_net_buttons(False)
            return
        self._mon_stop.set()
        self._net_panel_status("正在停止…", C_MUTED)
        self._log_text("已请求停止网络监测…", "info")

    def _set_net_buttons(self, running):
        for btn, state in ((getattr(self, "_net_btn_start", None),
                            "disabled" if running else "normal"),
                           (getattr(self, "_net_btn_stop", None),
                            "normal" if running else "disabled")):
            if btn is not None:
                try:
                    btn.config(state=state)
                except Exception:
                    pass

    def _net_panel_status(self, text, color=C_MUTED):
        try:
            dlg = self._net_panel
            if dlg is None or not dlg.winfo_exists():
                return
            self._net_status_lbl.config(text=text, fg=color)
        except Exception:
            pass

    def _net_append(self, text, tag="info"):
        try:
            dlg = self._net_panel
            if dlg is None or not dlg.winfo_exists() or self._net_text is None:
                return
            self._net_text.config(state="normal")
            self._net_text.insert("end", "[%s] " % time.strftime("%H:%M:%S"), ("ts",))
            self._net_text.insert("end", text + "\n", (tag,))
            self._net_text.see("end")
            self._net_text.config(state="disabled")
        except Exception:
            pass

    def _net_summary(self, text):
        try:
            dlg = self._net_panel
            if dlg is None or not dlg.winfo_exists():
                return
            self._net_summary_lbl.config(text=text)
        except Exception:
            pass

    def _net_live_summary(self):
        endpoints = sorted("%s:%s" % (h, p) for (_proto, h, p) in self._net_endpoints)
        if not endpoints:
            return
        shown = endpoints[-6:]
        more = "…" if len(endpoints) > len(shown) else ""
        self._net_summary("已发现 %d 个远端端点：%s%s"
                          % (len(endpoints), "、".join(shown), more))

    # ---------------- 网络监测：后台采样 ----------------
    def _monitor_worker(self, include_all, pid, session):
        try:
            prev = snapshot_conns(pid=pid, include_all=include_all)
        except Exception as e:
            self.q.put(("net_raw", session, "首次采样失败：%s: %s"
                        % (type(e).__name__, e), "err"))
            self.q.put(("net_done", session))
            return
        self.q.put(("net_raw", session, "已建立基线：当前连接 %d 条（监听类不计入结论）"
                    % len(prev), "info"))
        while not self._mon_stop.is_set():
            # 平时按固定间隔采样；任务结束时会被立刻叫醒补采
            self._mon_sample.wait(timeout=MONITOR_INTERVAL)
            self._mon_sample.clear()
            if self._mon_stop.is_set():
                break
            try:
                cur = snapshot_conns(pid=pid, include_all=include_all)
            except Exception as e:
                self.q.put(("net_raw", session, "采样失败：%s: %s" % (type(e).__name__, e), "err"))
                continue
            for ev in diff_conns(prev, cur):
                self.q.put(("net_evt", session) + ev)
            prev = cur
        # 停止前再补一次采样：本地/局域网的短连接可能只活几十毫秒
        try:
            cur = snapshot_conns(pid=pid, include_all=include_all)
            for ev in diff_conns(prev, cur):
                self.q.put(("net_evt", session) + ev)
        except Exception:
            pass
        self.q.put(("net_done", session))

    # ---------------- 网络事件（主线程处理） ----------------
    def _on_net_event(self, kind, key, old_state, new_state):
        if not is_remote_peer(key):
            return
        proto, lh, lp, rh, rp = key
        if kind == "new":
            if new_state == "LISTENING":
                return
            self._net_endpoints.add((proto, rh, rp))
            self._net_live_summary()
            label = "新建连接"
            detail = new_state or ""
        elif kind == "changed":
            label = "状态变化"
            detail = "%s → %s" % (old_state, new_state)
        else:
            label = "连接结束"
            detail = old_state or ""
        if kind == "new" and detail in NET_STATE_OK:
            tag = "ok"
        elif kind == "new" and detail == "SYN_SENT":
            tag = "warn"
        else:
            tag = "info"
        text = "%s  %s  %s:%s → %s:%s  %s" % (label, proto, lh, lp, rh, rp, detail)
        self._net_append(text, tag)
        if kind == "new" and detail in NET_STATE_OK:
            self._log_text("网络：%s → %s:%s  %s（已发出且有回应）"
                           % (proto, rh, rp, detail), "ok")
        elif kind == "new" and detail == "SYN_SENT":
            self._log_text("网络：%s → %s:%s  只有 SYN_SENT，可能对方没接"
                           % (proto, rh, rp), "warn")

    def _on_net_done(self):
        self._mon_auto = False
        endpoints = sorted("%s:%s" % (h, p) for (_proto, h, p) in self._net_endpoints)
        if endpoints:
            summary = "本次监测发现 %d 个远端端点：%s" % (len(endpoints),
                                                        "、".join(endpoints))
        else:
            summary = "本次监测期内没有发现任何新增的外部连接"
        self._net_append("—— 监测结束：" + summary, "ok" if endpoints else "warn")
        self._net_summary(summary)
        self._net_panel_status("未监测", C_MUTED)
        self._set_net_buttons(False)
        self._log_text("网络监测结束：" + summary, "ok" if endpoints else "warn")

    # ---------------- 收集任务 ----------------
    def _collect_tasks(self):
        """返回 (tasks, delay)；参数不合法时弹窗并返回 None。"""
        try:
            delay = float(self.var_delay.get().strip() or "0")
        except ValueError:
            messagebox.showerror("参数错误", "「每条间隔」必须是数字")
            return None
        delay = max(0.0, delay)

        idx = self.notebook.index("current")
        tasks = []

        if idx == 0:
            name = self.var_name.get().strip()
            if not name:
                messagebox.showerror("参数错误", "姓名不能为空")
                return None
            try:
                score = parse_score_text(self.var_score.get())
            except ValueError as e:
                messagebox.showerror("参数错误", str(e))
                return None
            tasks.append((name, score))

        elif idx == 1:
            raw = self.txt_names.get("1.0", "end-1c")
            try:
                rows = parse_names_block(raw)
            except ValueError as e:
                messagebox.showerror("名单有误", str(e))
                return None
            if not rows:
                messagebox.showerror("名单为空", "请至少写一个学生姓名")
                return None
            default_s = self.var_batch_score.get().strip()
            default_score = None
            if default_s:
                try:
                    default_score = parse_score_text(default_s)
                except ValueError as e:
                    messagebox.showerror("参数错误", "统一分数：%s" % e)
                    return None
            for i, (name, score) in enumerate(rows, 1):
                if score is None:
                    if default_score is None:
                        messagebox.showerror(
                            "参数错误",
                            "第 %d 行（%s）没有写分数，且「统一分数」为空" % (i, name))
                        return None
                    score = default_score
                tasks.append((name, score))

        else:
            prefix = self.var_loop_name.get().strip() or "压测"
            try:
                count = int(self.var_loop_count.get().strip() or "0")
            except ValueError:
                messagebox.showerror("参数错误", "次数必须是整数")
                return None
            if count <= 0:
                messagebox.showerror("参数错误", "次数必须大于 0")
                return None
            try:
                lo = int(self.var_loop_min.get().strip() or "0")
                hi = int(self.var_loop_max.get().strip() or "100")
            except ValueError:
                messagebox.showerror("参数错误", "随机分数下限/上限必须是整数")
                return None
            if lo > hi:
                lo, hi = hi, lo
            for i in range(count):
                tasks.append(("%s%03d" % (prefix, i + 1),
                              int(round(lo + (hi - lo) * random.random()))))

        if len(tasks) > MAX_TASKS:
            messagebox.showerror("条数过多",
                                 "一次最多 %d 条，当前 %d 条" % (MAX_TASKS, len(tasks)))
            return None
        return tasks, delay

    # ---------------- 开始 / 停止 ----------------
    def _on_start(self):
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "正在执行中，请先点「停止」或等它跑完。")
            return
        if self.loading:
            messagebox.showinfo("提示", "模块还在加载，请稍候。")
            return

        simulate = bool(self.var_sim.get())
        dry = bool(self.var_dry.get())
        integration = bool(self.var_integration.get())
        client_path = None
        if integration:
            client_path, err = resolve_client_path(self.var_path.get())
            if err:
                auto = find_default_client()
                if auto:
                    client_path, err = auto, None
                    self.var_path.set(auto)
                    self._log_text("集成模式：自动找到 score_client.py → %s" % auto, "info")
            if err:
                messagebox.showerror(
                    "集成模式：路径不对",
                    err + "\n\n提示：\n"
                    "· 把 score_client.py 放到本程序同目录后重新打开，会自动填好；\n"
                    "· 或者点「浏览文件」选中它（选它所在文件夹也可以）。")
                return
        if not simulate and not dry and not integration and self.fn is None:
            messagebox.showerror(
                "无法开始",
                "还没加载 score_client.py。\n\n"
                "· 手上有模块：在顶部填路径，点「加载模块」；\n"
                "· 想原样跑它：勾选「集成模式」（子进程直跑，不 import）；\n"
                "· 暂时没有模块：勾选「模拟模式」先把流程试通。")
            return

        collected = self._collect_tasks()
        if not collected:
            return
        tasks, delay = collected

        self.stats = {"ok": 0, "fail": 0, "skip": 0}
        self._refresh_stats()
        self.stop_evt.clear()
        self._set_running(True)

        flags = []
        if simulate:
            flags.append("模拟模式")
        if dry:
            flags.append("dry-run")
        if integration:
            flags.append("集成模式")
        self._log_text("—— 开始提交，共 %d 条%s ——"
                       % (len(tasks), ("（%s）" % "、".join(flags)) if flags else ""), "info")

        if integration and not simulate and not dry:
            self._log_text("集成模式：直接以子进程运行 %s 的命令行模式（不 import）" % client_path,
                           "info")

        if self.var_net_auto.get():
            need_all = bool(self.var_net_all.get()) or integration
            if integration and need_all and not self.var_net_all.get():
                self._log_text("集成模式：子进程的连接属于子进程，网络监测已自动切到「包含所有进程」",
                               "info")
            self._start_net_monitor(include_all=need_all, auto=True)

        self.worker = threading.Thread(
            target=self._run_tasks,
            args=(list(tasks), delay, simulate, dry, integration, client_path),
            daemon=True)
        self.worker.start()

    def _on_stop(self):
        self.stop_evt.set()
        self._log_text("已请求停止，等当前这条结束…", "warn")

    def _set_running(self, running):
        self.btn_start.config(state="disabled" if running else "normal")
        self.btn_stop.config(state="normal" if running else "disabled")

    # ---------------- 后台提交 ----------------
    def _run_tasks(self, tasks, delay, simulate, dry, integration=False, client_path=None):
        fn = self.fn
        fn_name = self.fn_name or "submit_score"
        total = len(tasks)
        stopped = False

        for i, (name, score) in enumerate(tasks, 1):
            if self.stop_evt.is_set():
                stopped = True
                break
            prefix_txt = "[%d/%d] %s  %s  → " % (i, total, name, score)

            if dry:
                self.q.put(("log", prefix_txt + "dry-run %s(%r, %r)"
                            % (fn_name, name, score), "info"))
                self.q.put(("stat", "skip"))
            else:
                try:
                    if simulate:
                        desc, result = "模拟", mock_submit(name, score)
                    elif integration:
                        result = run_client_cli(client_path, name, score)
                        desc = "集成"
                    else:
                        desc, result = invoke(fn, fn_name, name, score)
                    ok, msg = normalize_result(result)
                    if isinstance(result, dict) and result.get("best") is not None:
                        msg += "（本次 %s / 最好 %s）" % (result.get("score"),
                                                       result.get("best"))
                    tag = "ok" if ok else "err"
                    self.q.put(("log", prefix_txt + ("OK  %s" % msg if ok else "FAIL  %s" % msg), tag))
                    self.q.put(("stat", "ok" if ok else "fail"))
                except Exception as e:
                    self.q.put(("log", prefix_txt + "EXC  %s: %s"
                                % (type(e).__name__, e), "err"))
                    tb = traceback.format_exc(limit=3).rstrip()
                    if tb:
                        self.q.put(("log", tb, "err"))
                    self.q.put(("stat", "fail"))

            if self._mon_thread is not None and self._mon_thread.is_alive():
                self._mon_sample.set()      # 叫监测线程立刻补采一次
            if delay > 0 and i < total:
                deadline = time.time() + delay
                while time.time() < deadline and not self.stop_evt.is_set():
                    time.sleep(0.05)

        if stopped:
            self.q.put(("log", "已手动停止", "warn"))
        if self._mon_auto and self._mon_thread is not None and self._mon_thread.is_alive():
            # 只置停止标志，不碰 Tk 控件（这里在后台线程里）
            self._mon_stop.set()
        self.q.put(("done",))

    # ---------------- 主线程轮询 ----------------
    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                self._handle(item)
        except Empty:
            pass
        self.root.after(100, self._poll)

    def _handle(self, item):
        kind = item[0]
        if kind == "log":
            self._log_text(item[1], item[2])
        elif kind == "stat":
            self.stats[item[1]] = self.stats.get(item[1], 0) + 1
            self._refresh_stats()
        elif kind == "loaded":
            self._on_loaded(item[1], item[2], item[3], item[4])
        elif kind == "done":
            self._set_running(False)
            self._log_text("—— 本轮结束：成功 %d · 失败 %d · 跳过 %d ——"
                           % (self.stats["ok"], self.stats["fail"], self.stats["skip"]),
                           "info")
        elif kind == "net_evt":
            if item[1] == self._mon_session:
                self._on_net_event(item[2], item[3], item[4], item[5])
        elif kind == "net_raw":
            if item[1] == self._mon_session:
                self._net_append(item[2], item[3])
                self._log_text("网络监测：" + item[2], "info")
        elif kind == "net_done":
            if item[1] == self._mon_session:
                self._on_net_done()

    # ---------------- 小工具 ----------------
    def _refresh_stats(self):
        total = self.stats["ok"] + self.stats["fail"] + self.stats["skip"]
        parts = ["总计 %d" % total, "成功 %d" % self.stats["ok"],
                 "失败 %d" % self.stats["fail"]]
        if self.stats["skip"]:
            parts.append("跳过 %d" % self.stats["skip"])
        self.lbl_stat.config(text=" · ".join(parts))

    def _log_text(self, text, tag="info"):
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", "[%s] " % time.strftime("%H:%M:%S"), ("ts",))
        self.txt_log.insert("end", text + "\n", (tag,))
        self.txt_log.see("end")
        self.txt_log.config(state="disabled")

    def _clear_log(self):
        self.txt_log.config(state="normal")
        self.txt_log.delete("1.0", "end")
        self.txt_log.config(state="disabled")
        self.stats = {"ok": 0, "fail": 0, "skip": 0}
        self._refresh_stats()

    def _on_close(self):
        self.stop_evt.set()
        self._mon_stop.set()
        try:
            self.root.destroy()
        except Exception:
            pass


def parse_names_block_safe(text):
    try:
        return parse_names_block(text)
    except ValueError:
        return []


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    App(root)
    try:
        root.state("zoomed")
    except Exception:
        try:
            root.geometry("1000x720")
        except Exception:
            pass
    root.mainloop()


if __name__ == "__main__":
    main()
