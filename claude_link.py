# リンクペイントの Claude 連携（既定で オン。設定の メニューで 切れる。2026-12-10）
# Claude が 見せたい 画像を「見る フォルダ」（config.json の watch_dir）に 置く → 左の 一覧に「●」付きで 出る。
#   新しい 画像が 来ても 今 開いて いる 絵は 変えない（一覧の 印・窓の 名前の 件数・タスクバーの 点滅だけ）。
#   その 画像に 描いて 保存すると、元は 変えずに 同じ フォルダへ「元の名前_印1.png」を 作り、marks_file に 足す。
#   Claude の アプリが 動いて いる 間は 窓を 出し、閉じたら 隠す。
import ctypes
import datetime
import json
import os
import subprocess
import time
import tkinter as tk
from tkinter import ttk

from PIL import Image

from paint_core import ACC, BTN, PANE, SUB, TEXT, NativeEdit, set_ime

# 場所は config.json（または 起動の 引数）で 決める。コードには 書かない
ROOT = ""   # 見る フォルダ（Claude が 画像を 置く 所）
SAVE = ""   # 新しい キャンバスの 絵を 連番をつけて保存する 所
MARKS = ""  # 保存した 物の 一覧（Claude が 読む）


def set_paths(cfg):
    """cfg：watch_dir（要る）・save_dir・marks_file（無ければ 見る フォルダの 中）"""
    global ROOT, SAVE, MARKS
    w = (cfg.get("watch_dir") or "").strip()
    ROOT = os.path.abspath(os.path.expandvars(os.path.expanduser(w))) if w else ""
    s = (cfg.get("save_dir") or "").strip()
    SAVE = os.path.abspath(os.path.expandvars(os.path.expanduser(s))) if s else (os.path.join(ROOT, "描いた絵") if ROOT else "")
    m = (cfg.get("marks_file") or "").strip()
    MARKS = os.path.abspath(os.path.expandvars(os.path.expanduser(m))) if m else (os.path.join(ROOT, "marks.json") if ROOT else "")
EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
POLL_MS = 1500
CLAUDE_MS = 4000


def claude_running():
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq claude.exe", "/NH", "/FO", "CSV"],
                             capture_output=True, text=True, creationflags=0x08000000, timeout=5).stdout
        return "claude.exe" in out.lower()
    except Exception:
        return True


def scan(d):
    """d の 中の 画像だけ（下の フォルダは 見ない）：[(時刻, 大きさ, path, 名前)] 新しい 順"""
    out = []
    if not d or not os.path.isdir(d):
        return out
    try:
        it = list(os.scandir(d))
    except OSError:
        return out
    for e in it:
        if e.name.startswith(".") or os.path.splitext(e.name)[1].lower() not in EXTS:
            continue
        try:
            if not e.is_file():
                continue
            st = e.stat()
        except OSError:
            continue
        out.append((max(st.st_mtime, st.st_ctime), st.st_size, e.path, e.name))
    out.sort(reverse=True)
    return out


def dir_tree(roots):
    """フォルダだけを 全部：[(path, 親 path か "", 名前, 時刻)]（画像は 数えない＝軽い）"""
    out = []

    def walk(d, par, name, depth):
        try:
            mt = os.stat(d).st_mtime
        except OSError:
            return
        out.append((d, par, name, mt))
        if depth > 12:
            return
        try:
            subs = sorted((e for e in os.scandir(d) if not e.name.startswith(".") and e.is_dir()), key=lambda e: e.name.lower())
        except OSError:
            return
        for e in subs:
            walk(e.path, d, e.name, depth + 1)
    for r in roots:
        if r and os.path.isdir(r):
            walk(r, "", os.path.basename(r) or r, 0)
    return out


STABLE = 1.5  # 書き終わりと 見なす 秒


def readable(p):
    try:
        with Image.open(p) as im:
            im.load()
        return True
    except Exception:
        return False


def same_pixels(img, path):
    """img と path の 画像が 1 点も ちがわないか（大きさ・透け も 比べる）"""
    try:
        with Image.open(path) as o:
            o = o.convert("RGBA")
            a = img.convert("RGBA")
            return o.size == a.size and o.tobytes() == a.tobytes()  # 色と 透けを 全部 比べる
    except Exception:
        return False


def in_root(p):
    if not ROOT or not p:
        return False
    try:
        return os.path.commonpath([os.path.abspath(p), ROOT]) == ROOT
    except ValueError:
        return False


class ClaudeLink:
    def __init__(self, core):
        self.c = core
        self.on = False
        self.files, self.known, self.pending, self.fresh = [], {}, {}, set()
        self.view = []
        self.shown = None
        self.panel = tk.Frame(core.body, bg=PANE)
        # 送る 時の コメント欄：絵の 下に いつも 出す（窓を 前に 出さない。書きながら 絵を 見る・ペンで 描ける。2026-12-10 ケイさん）
        # 絵の 下だけ（左の 一覧は 下まで）。絵との 間の 仕切りで 上下の 幅を 変えられる（覚える）
        self.vp = tk.PanedWindow(core.body, orient="vertical", bg="#3a3350", sashwidth=6, bd=0)
        self.cbox = tk.Frame(core.body, bg="#2a2338")
        head = tk.Frame(self.cbox, bg="#2a2338")
        head.pack(fill="x", padx=8, pady=(6, 2))
        tk.Label(head, text="✎ コメント（Claude へ送る）", bg=ACC, fg="#1a1424", font=("BIZ UDPGothic", 10, "bold"),
                 padx=8).pack(side="left")
        tk.Label(head, text="書きながら絵を見る・ペンで描ける", bg="#2a2338", fg=SUB).pack(side="left", padx=8)
        tk.Button(head, text="送る  Ctrl+Enter", command=self.send_now, bg=ACC, fg="#1a1424", relief="flat",
                  padx=14).pack(side="right")
        self.cedge = tk.Frame(self.cbox, bg="#8a80a8", padx=2, pady=2)  # はっきり 見える 縁（打って いる 間は 黄色）
        self.cedge.pack(fill="both", expand=True, padx=8, pady=(2, 8))
        # 入力欄は 前の「送る」窓と 同じ 部品・同じ 設定（tk.Text・字体・色。12-10 ケイさん「前の ポップアップと 同じ 入力方法で」）
        # 12-10：変換中の 字が 白い 別窓に 出るので、Windows の 本物の 入力欄（NativeEdit）に。字体・色・大きさは 同じ
        def c_focus(on):
            self.cedge.config(bg=ACC if on else "#8a80a8")
            self.ctext.after(30, lambda: set_ime(self.ctext, True)) if on else set_ime(self.ctext, False)
        self.ctext = NativeEdit(self.cedge, width=80, height=3, on_ctrl_enter=self.send_now, on_escape=self.leave_comment,
                                on_focus=c_focus)
        self.ctext.pack(fill="both", expand=True)

        def keep_ch(_e):
            h = self.cbox.winfo_height()
            if h > 40 and h != self.c.st.get("cbox_h"):
                self.c.st["cbox_h"] = h
                self.c.save_st()
        self.vp.bind("<ButtonRelease-1>", keep_ch)

        # コメント欄は クリックした 時だけ 打つ 状態に。ほかを クリックしたら 欄から 抜ける（キー・Ctrl+Z が 絵と 一覧へ 効く。12-10）
        def leave_c(e):
            if self.ctext.has_focus():  # 欄の 中の クリックは Tk に 来ない
                w = e.widget
                self.ctext.unfocus(w if isinstance(w, ttk.Treeview) else self.c.cv)
        core.r.bind_all("<ButtonPress>", leave_c, add="+")
        tk.Label(self.panel, text="Claude から届いた画像", bg=PANE, fg=ACC, anchor="w").pack(fill="x", padx=6, pady=(6, 2))
        self.cur, self.hist, self.hpos = "", [], -1  # 今の フォルダ・戻る／進むの 歴史
        self.dmt, self.fresh_dirs, self.tree_sig = {}, set(), None
        self.rows = {}  # 右の 行 iid → path（フォルダは ("dir", path)）
        sty = ttk.Style()
        sty.configure("Link.Treeview", background=PANE, fieldbackground=PANE, foreground=TEXT, font=("BIZ UDPGothic", 10),
                      rowheight=19, borderwidth=0)
        sty.layout("Link.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        sty.map("Link.Treeview", background=[("selected", "#3a3020")], foreground=[("selected", ACC)])
        nav = tk.Frame(self.panel, bg=PANE)
        nav.pack(fill="x", padx=6, pady=(0, 3))
        nb = dict(BTN, padx=6)
        self.bk = tk.Button(nav, text="←", command=lambda: self.hist_go(-1), **nb)
        self.fw = tk.Button(nav, text="→", command=lambda: self.hist_go(1), **nb)
        self.upb = tk.Button(nav, text="↑", command=self.go_up, **nb)
        for b in (self.bk, self.fw, self.upb):
            b.pack(side="left", padx=1)
        self.crumb = tk.Frame(nav, bg=PANE)
        self.crumb.pack(side="left", padx=8, fill="x", expand=True)
        flt = tk.Frame(self.panel, bg=PANE)
        flt.pack(fill="x", padx=6, pady=(0, 4))
        self.days = tk.IntVar(value=int(core.st.get("list_days", 0) or 0))
        tk.Spinbox(flt, from_=0, to=999, width=4, textvariable=self.days, bg="#15121c", fg=TEXT, buttonbackground=PANE,
                   relief="flat", insertbackground=TEXT, command=self.keep_days).pack(side="left")
        tk.Label(flt, text="日以内（0 で全部）", bg=PANE, fg=SUB).pack(side="left", padx=(2, 10))
        self.days.trace_add("write", lambda *_a: self.c.r.after_idle(self.keep_days))
        self.show_hid = tk.BooleanVar(value=False)
        tk.Checkbutton(flt, text="隠した物も見る", variable=self.show_hid, command=self.fill, bg=PANE, fg=SUB, selectcolor="#15121c",
                       activebackground=PANE, activeforeground=TEXT, takefocus=0).pack(side="left")
        body = tk.PanedWindow(self.panel, orient="horizontal", bg="#0e0b14", sashwidth=3, bd=0)
        body.pack(fill="both", expand=True)
        self.tv = ttk.Treeview(body, style="Link.Treeview", show="tree", selectmode="browse", takefocus=0)
        self.tv.tag_configure("cur", foreground=ACC)
        self.tv.tag_configure("new", foreground="#7de08a")
        self.tv.bind("<<TreeviewSelect>>", self.on_tree)
        self.tv.bind("<<TreeviewClose>>", lambda e: self.c.r.after_idle(self.open_all))  # 木は いつも 全部 開く
        # 木を たたむ 細い 帯（押すと 開く／たたむ。初めは たたむ。状態を 覚える）
        self.strip = tk.Button(body, text="»", command=self.toggle_tree, bg="#3a3448", fg=TEXT, anchor="n", pady=4, activebackground=ACC,
                               relief="flat", bd=0, padx=0, takefocus=0, font=("BIZ UDPGothic", 9))
        body.add(self.strip, width=14, minsize=14, stretch="never")
        self.tree_need = 150
        self.body2 = body

        def keep_tree_w(_e):  # 境目を 動かしたら 幅を 覚える
            w = self.tv.winfo_width()
            if self.tree_shown() and w > 20 and w != self.c.st.get("tree_w"):
                self.c.st["tree_w"] = w
                self.c.save_st()
        body.bind("<ButtonRelease-1>", keep_tree_w)
        rf = tk.Frame(body, bg=PANE)
        body.add(rf)
        self.rf = rf
        if core.st.get("tree_open", False):
            self.c.r.after_idle(lambda: self.show_tree(True))
        self.lb = ttk.Treeview(rf, style="Link.Treeview", show="tree", selectmode="browse")
        sb = ttk.Scrollbar(rf, command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.lb.pack(fill="both", expand=True)
        for t, c in (("dir", ACC), ("new", "#7de08a"), ("mark", "#f0c878"), ("hid", "#5c5470")):
            self.lb.tag_configure(t, foreground=c)
        self.lb.bind("<<TreeviewSelect>>", self.on_pick)

        def dbl(e):
            v = self.rows.get(self.lb.identify_row(e.y))
            if isinstance(v, tuple):
                self.go(v[1])
            elif v:
                self.edit_comment(v)
            return "break"
        self.lb.bind("<Double-Button-1>", dbl)
        self.lb.bind("<Return>", lambda e: (lambda v: isinstance(v, tuple) and self.go(v[1]))(self.rows.get(self.lb.focus())) or "break")
        self.lb.bind("<Button-3>", self.menu)
        # 戻る・進む：マウスの 横の ボタン・Alt+←→（くり返せる）
        for w in (core.r,):
            w.bind("<Alt-Left>", lambda e: self.on and (self.hist_go(-1), "break")[1])
            w.bind("<Alt-Right>", lambda e: self.on and (self.hist_go(1), "break")[1])
            w.bind("<Alt-Up>", lambda e: self.on and (self.go_up(), "break")[1])
            w.bind_all("<Button-4>", lambda e: self.on and self.hist_go(-1), add="+")
            w.bind_all("<Button-5>", lambda e: self.on and self.hist_go(1), add="+")
        self.bar = tk.Frame(core.extra_bar, bg=PANE)
        tk.Button(self.bar, text="← 前", command=lambda: self.step(-1), **BTN).pack(side="left", padx=2, pady=(0, 5))
        tk.Button(self.bar, text="次 →", command=lambda: self.step(1), **BTN).pack(side="left", padx=2, pady=(0, 5))
        tk.Button(self.bar, text="↻ 更新", command=lambda: self.check(manual=True), **BTN).pack(side="left", padx=(10, 2), pady=(0, 5))
        tk.Button(self.bar, text="コメント", command=lambda: self.c.path and self.edit_comment(self.c.path), **BTN).pack(side="left", padx=2, pady=(0, 5))
        tk.Button(self.bar, text="印を保存", command=self.save_mark, bg=ACC, fg="#1a1424", relief="flat", padx=12).pack(side="left", padx=(10, 2), pady=(0, 5))
        tk.Label(self.bar, text="元の画像は変えず、別名で保存", bg=PANE, fg=SUB).pack(side="left", padx=6)
        self.stat = tk.Frame(core.extra_bar, bg=PANE)
        self.stat.pack(side="right", padx=6)
        self.lab = {}
        for k in ("link", "poll", "auto"):
            l = tk.Label(self.stat, bg=PANE, fg=TEXT, cursor="hand2", font=("BIZ UDPGothic", 10))
            l.pack(side="left", padx=6, pady=(0, 5))
            l.bind("<Button-1>", lambda e, k=k: self.toggle(k))
            self.lab[k] = l
        self.last = ""
        self.var = tk.BooleanVar(value=False)
        core.setm.add_checkbutton(label="Claude 連携", variable=self.var, command=lambda: self.set_on(self.var.get()))
        self.auto = tk.BooleanVar(value=core.st.get("serial_save", core.st.get("auto_save", True)))
        core.setm.add_checkbutton(label="連番をつけて保存", variable=self.auto, command=self.keep_auto)
        core.setm.add_command(label="連携のフォルダ…", command=self.folder_dialog)
        self.save_cfg = lambda cfg: None  # 起動側が 差しこむ（config.json に 書く）
        self.cfg = {}
        self.autopoll = tk.BooleanVar(value=core.st.get("auto_poll", True))
        core.setm.add_checkbutton(label="一覧の自動更新", variable=self.autopoll, command=self.keep_poll)
        core.on_save_hook = self.on_save
        core.st.pop("auto_marks", None)  # 前の 自動保存の 覚えは 使わない
        core.st.pop("autosave_on", None)
        core.title_extra = lambda: ("（連番をつけて保存）" if self.on and self.auto.get() else "") + (f"（新着 {len(self.fresh)}）" if self.on and self.fresh else "")
        # ↑↓：窓の どこに フォーカスが あっても 一覧の 前後へ（字を 打つ 欄だけ 除く）
        def updown(e, d):
            if not self.on or not core.key_ok(e):
                return None
            self.step(d)
            return "break"
        for w in (core.r, self.lb):
            w.bind("<Up>", lambda e: updown(e, -1))
            w.bind("<Down>", lambda e: updown(e, 1))
        core.r.bind("<Left>", lambda e: self.on and (self.step(-1), "break")[1])
        core.r.bind("<Right>", lambda e: self.on and (self.step(1), "break")[1])
        # Claude の アプリが 動いて いるかは 別の 糸で 調べる（画面を 止めない）
        self.claude_now = True

        def bg():
            while True:
                self.claude_now = claude_running()
                time.sleep(CLAUDE_MS / 1000)
        import threading
        threading.Thread(target=bg, daemon=True).start()
        self.poll()
        self.watch_claude()

    def set_on(self, on):
        self.on = on
        self.var.set(on)
        self.c.st["claude_link"] = on
        self.c.save_st()
        if on:
            if str(self.panel) not in self.c.body.panes():
                self.c.body.add(self.panel, before=self.c.cv, width=440)
            if str(self.vp) not in [str(p) for p in self.c.body.panes()]:  # 絵と コメント欄を 上下に
                self.c.body.add(self.vp, after=self.c.cv, stretch="always")
                self.c.body.forget(self.c.cv)
                self.vp.add(self.c.cv, stretch="always")
                self.vp.add(self.cbox, height=max(70, int(self.c.st.get("cbox_h", 110))), minsize=60, stretch="never")
                tk.Misc.lift(self.c.cv, self.vp)  # 仕切りの 部品より 手前に（絵が 隠れない）
                tk.Misc.lift(self.cbox, self.vp)
            self.bar.pack(side="left", fill="x")
            if not self.cur or not os.path.isdir(self.cur) or not self.in_tree(self.cur):
                last = self.c.st.get("list_dir") or ""  # 最後に 開いて いた フォルダ（無くなって いれば 見る フォルダ）
                start = last if last and os.path.isdir(last) and self.in_tree(last) else ROOT
                self.cur, self.hist, self.hpos = start, [start] if start else [], 0 if start else -1
            self.dmt, self.fresh_dirs = {}, set()
            self.refresh_tree()
            self.load_cur()
            self.mark_tree()
            lf = self.c.st.get("list_file") or ""  # 最後に 選んで いた 画像（何も 開いて いない 時だけ）
            if lf and not self.c.path and not self.c.dirty and os.path.isfile(lf) and self.k(os.path.dirname(lf)) == self.k(self.cur):
                self.open(lf)
        else:
            self.c.body.forget(self.panel)
            self.bar.pack_forget()
            if str(self.vp) in [str(p) for p in self.c.body.panes()]:
                self.vp.forget(self.c.cv)
                self.vp.forget(self.cbox)
                self.c.body.add(self.c.cv, after=self.vp, stretch="always")
                self.c.body.forget(self.vp)
            self.fresh.clear()
        self.c.update_title()
        self.show_state()

    # ---- 一覧 ----
    def own_saves(self):
        """使う人が 保存した 物：[(path, 元の画像の path か None)]、保存した 順（同じ 物は 最初の 1 回）"""
        try:
            marks = json.load(open(MARKS, encoding="utf-8")) if MARKS and os.path.exists(MARKS) else []
        except Exception:
            marks = []
        last = {}
        for m in marks:  # 番号・コメントは その 物の 最後の 行
            last[os.path.normcase(os.path.abspath(m.get("path") or ""))] = m
        self.mark_info = last
        out, seen = [], set()
        for m in marks:
            p = os.path.abspath(m.get("path") or "")
            k = os.path.normcase(p)
            if not m.get("path") or k in seen or not os.path.exists(p):
                continue
            seen.add(k)
            src = m.get("src")
            src = os.path.normcase(os.path.abspath(os.path.join(ROOT, src))) if src and not os.path.isabs(src) else (
                os.path.normcase(os.path.abspath(src)) if src else None)
            out.append((p, src))
        return out

    def tag(self, p):
        """一覧の 頭：#番号 と、コメントが あれば ✎"""
        m = getattr(self, "mark_info", {}).get(os.path.normcase(os.path.abspath(p)))
        if not m:
            return ""
        no = f"#{m['no']} " if m.get("no") else ""
        return no + ("✎ " if (m.get("comment") or "").strip() else "")

    # ---- フォルダの 移動 ----
    def roots(self):
        r = [ROOT] if ROOT else []
        if SAVE and not in_root(SAVE):
            r.append(SAVE)
        return r

    def in_tree(self, d):
        k = self.k(d)
        for r in self.roots():
            try:
                if os.path.commonpath([k, self.k(r)]) == self.k(r):
                    return True
            except ValueError:
                pass
        return False

    def go(self, d, push=True):
        if not d or not os.path.isdir(d):
            return
        if push and (self.hpos < 0 or self.k(self.hist[self.hpos]) != self.k(d)):
            self.hist = self.hist[:self.hpos + 1] + [d]
            self.hpos = len(self.hist) - 1
        self.cur = d
        if self.c.st.get("list_dir") != d:
            self.c.st["list_dir"] = d
            self.c.save_st()
        self.fresh_dirs.discard(self.k(d))
        self.load_cur()
        self.mark_tree()

    def hist_go(self, n):
        i = self.hpos + n
        while 0 <= i < len(self.hist) and not os.path.isdir(self.hist[i]):
            i += n
        if 0 <= i < len(self.hist):
            self.hpos = i
            self.go(self.hist[i], push=False)

    def go_up(self):
        if self.cur and any(self.k(self.cur) == self.k(r) for r in self.roots()):
            return
        p = os.path.dirname(self.cur)
        if p and self.in_tree(p):
            self.go(p)

    def load_cur(self):
        """今の フォルダの 画像を 読み直す（届いた 印は 付けない）"""
        self.files = scan(self.cur)
        self.known = {f[2]: (f[0], f[1]) for f in self.files}
        self.pending = {}
        self.fill()

    def refresh_tree(self):
        """左の 木：フォルダが 増えた・消えた 時だけ 作り直す。中身が 変わった フォルダに ●"""
        tree = dir_tree(self.roots())
        sig = tuple(t[0] for t in tree)
        for d, _p, _n, mt in tree:
            k = self.k(d)
            old = self.dmt.get(k)
            if old is not None and mt != old and k != self.k(self.cur):
                self.fresh_dirs.add(k)
            self.dmt[k] = mt
        if sig != self.tree_sig:
            self.tree_sig = sig
            self.tv.delete(*self.tv.get_children())
            for d, par, name, _mt in tree:
                self.tv.insert(par, "end", iid=d, text="📁 " + name, open=True)
            if True:  # いちばん 長い 名前が 切れない 幅（覚えた 幅が 狭ければ こちら）
                import tkinter.font as tkfont
                f = tkfont.Font(font=("BIZ UDPGothic", 10))
                depth = {}
                for d, par, name, _mt in tree:
                    depth[d] = depth.get(par, -1) + 1
                need = max((depth[d] * 20 + 24 + f.measure("● 📁 " + name) for d, _p, name, _m in tree), default=130)
                self.tree_need = max(130, need + 10)
                if self.tree_shown():
                    self.body2.paneconfig(self.tv, width=max(self.tree_need, int(self.c.st.get("tree_w", 0))))
        self.mark_tree()

    def tree_shown(self):
        return str(self.tv) in [str(p) for p in self.body2.panes()]

    def toggle_tree(self):
        self.show_tree(not self.tree_shown())

    def show_tree(self, on):
        b = self.body2
        if on and not self.tree_shown():
            b.add(self.tv, before=self.strip, width=max(self.tree_need, int(self.c.st.get("tree_w", 0))))
            self.strip.config(text="«")
        elif not on and self.tree_shown():
            b.forget(self.tv)
            self.strip.config(text="»")
        if self.c.st.get("tree_open", False) != on:
            self.c.st["tree_open"] = on
            self.c.save_st()

    def open_all(self):
        def op(i):
            self.tv.item(i, open=True)
            for c in self.tv.get_children(i):
                op(c)
        for i in self.tv.get_children():
            op(i)

    def mark_tree(self):
        self.tree_busy = True
        for d in self.tv.tag_has("cur") + self.tv.tag_has("new"):
            self.tv.item(d, tags=())
        for d in self.tree_sig or ():
            k = self.k(d)
            name = os.path.basename(d) or d
            if k in self.fresh_dirs:
                self.tv.item(d, text="● 📁 " + name, tags=("new",))
            elif self.tv.item(d, "text") != "📁 " + name:
                self.tv.item(d, text="📁 " + name)
        if self.cur and self.tv.exists(self.cur):
            self.tv.item(self.cur, tags=("cur",))
            if self.tv.selection() != (self.cur,):
                self.tv.selection_set(self.cur)
            self.tv.see(self.cur)
        self.c.r.after_idle(lambda: setattr(self, "tree_busy", False))
        # パンくず：押すと そこへ
        for w in self.crumb.winfo_children():
            w.destroy()
        root = next((r for r in self.roots() if self.cur and self.in_tree(self.cur) and
                     os.path.commonpath([self.k(self.cur), self.k(r)]) == self.k(r)), None)
        if root:
            parts, d = [], self.cur
            while True:
                parts.append(d)
                if self.k(d) == self.k(root):
                    break
                d = os.path.dirname(d)
            for n, d in enumerate(reversed(parts)):
                if n:
                    tk.Label(self.crumb, text="›", bg=PANE, fg=SUB).pack(side="left")
                last = n == len(parts) - 1
                l = tk.Label(self.crumb, text=os.path.basename(d) or d, bg=PANE, fg=ACC if last else TEXT, cursor="hand2")
                l.pack(side="left", padx=1)
                l.bind("<Button-1>", lambda e, d=d: self.go(d))
        self.bk.config(state="normal" if self.hpos > 0 else "disabled")
        self.fw.config(state="normal" if self.hpos < len(self.hist) - 1 else "disabled")
        self.upb.config(state="disabled" if not self.cur or any(self.k(self.cur) == self.k(r) for r in self.roots()) else "normal")

    def on_tree(self, _e):
        if getattr(self, "tree_busy", False):
            return
        s = self.tv.selection()
        if s and self.k(s[0]) != self.k(self.cur):
            self.go(s[0])

    # ---- 隠す・日数 ----
    def hidden(self):
        return set(self.c.st.get("hidden_files", []))

    def set_hidden(self, p, on):
        h = self.hidden()
        (h.add if on else h.discard)(self.k(p))
        self.c.st["hidden_files"] = sorted(h)
        self.c.save_st()
        self.fill()

    def keep_days(self):
        try:
            v = max(0, int(self.days.get()))
        except (tk.TclError, ValueError):
            return
        if v != self.c.st.get("list_days", 0):
            self.c.st["list_days"] = v
            self.c.save_st()
            self.fill()

    def menu(self, e):
        iid = self.lb.identify_row(e.y)
        v = self.rows.get(iid)
        if not v:
            return
        m = tk.Menu(self.c.r, tearoff=0, bg=PANE, fg=TEXT, activebackground=ACC, activeforeground="#1a1424")
        if isinstance(v, tuple):
            m.add_command(label="開く", command=lambda: self.go(v[1]))
        else:
            if getattr(self, "mark_info", {}).get(self.k(v)):
                m.add_command(label="コメント", command=lambda: self.edit_comment(v))
            if self.k(v) in self.hidden():
                m.add_command(label="一覧に戻す", command=lambda: self.set_hidden(v, False))
            else:
                m.add_command(label="一覧から隠す（ファイルは消さない）", command=lambda: self.set_hidden(v, True))
        m.tk_popup(e.x_root, e.y_root)
        return "break"

    def fill(self):
        """右：今の フォルダの 中身。フォルダが 上、画像が 下（新しい 順）。
        使う人の 印は 元の 画像の すぐ 下に 保存した 順で 固定。日数より 古い 物・隠した 物は 出さない"""
        own = self.own_saves()
        key = self.k
        own_set = {key(p) for p, _s in own}
        here = key(self.cur)
        hid = self.hidden()
        show_hid = self.show_hid.get()
        try:
            days = max(0, int(self.days.get()))
        except (tk.TclError, ValueError):
            days = 0
        since = time.time() - days * 86400 if days else 0
        rows = []  # (表示, 値, tag)
        try:
            subs = sorted((e.path for e in os.scandir(self.cur) if e.is_dir() and not e.name.startswith(".")),
                          key=lambda p: os.path.basename(p).lower()) if self.cur else []
        except OSError:
            subs = []
        for d in subs:
            rows.append((("● " if key(d) in self.fresh_dirs else "") + "📁 " + os.path.basename(d), ("dir", d), "dir"))
        srcs = {key(f[2]) for f in self.files}
        nest = [(p, src) for p, src in own if key(os.path.dirname(p)) == here and src in srcs]
        placed = set()
        for f in self.files:
            if key(f[2]) in own_set and any(key(f[2]) == key(p) for p, src in nest if src):
                continue  # 印は 元の 下に 出す
            if since and f[0] < since:
                continue
            h = key(f[2]) in hid
            if h and not show_hid:
                continue
            tg = "hid" if h else ("new" if f[2] in self.fresh else ("mark" if key(f[2]) in own_set else ""))
            rows.append((("● " if f[2] in self.fresh else "") + f"{time.strftime('%m/%d %H:%M', time.localtime(f[0]))}  {self.tag(f[2])}{f[3]}", f[2], tg))
            for p, src in nest:
                if src == key(f[2]) and key(p) not in placed:
                    placed.add(key(p))
                    rows.append((f"    └ {self.tag(p)}{os.path.basename(p)}", p, "hid" if h else "mark"))
        self.view = [v for _t, v, _g in rows if isinstance(v, str)]
        self.rows = {}
        self.lb.delete(*self.lb.get_children())
        cur = key(self.c.path) if self.c.path else None
        sel = None
        for text, v, tg in rows:
            iid = self.lb.insert("", "end", text=text, tags=(tg,) if tg else ())
            self.rows[iid] = v
            if isinstance(v, str) and cur and key(v) == cur:
                sel = iid
        if sel:
            self.lb.selection_set(sel)
            self.lb.focus(sel)
            self.lb.see(sel)
        self.c.update_title()

    def on_pick(self, _e):
        s = self.lb.selection()
        if not s:
            return
        p = self.rows.get(s[0])
        if isinstance(p, tuple):
            return
        if p and (not self.c.path or os.path.normcase(os.path.abspath(p)) != os.path.normcase(os.path.abspath(self.c.path))):
            self.open(p)

    def open(self, p):
        if self.c.open_path(p):
            self.fresh.discard(p)
            self.c.st["list_file"] = p
            self.c.save_st()
        self.fill()  # やめた 時も 一覧の 選びを 今の 絵に 戻す
        self.leave_comment()

    def step(self, d):
        items = [p for p in getattr(self, "view", []) if p]
        if not items:
            return
        key = lambda p: os.path.normcase(os.path.abspath(p))
        cur = key(self.c.path) if self.c.path else None
        i = next((n for n, p in enumerate(items) if key(p) == cur), -1)
        self.open(items[max(0, min(len(items) - 1, i + d if i >= 0 else 0))])

    def keep_auto(self):
        self.c.st["serial_save"] = self.auto.get(); self.c.st.pop("auto_save", None)
        self.c.save_st()
        self.c.update_title()
        self.show_state()

    def folder_dialog(self):
        """見る フォルダ・保存先・一覧の ファイルを 選ぶ 窓"""
        from tkinter import filedialog
        d = tk.Toplevel(self.c.r, bg=PANE)
        d.title("連携のフォルダ")
        d.transient(self.c.r)
        rows = [("watch_dir", "見るフォルダ（Claude が画像を置く所）", ROOT, "dir"),
                ("save_dir", "描いた絵の保存先", SAVE, "dir"),
                ("marks_file", "保存の一覧（Claude が読む）", MARKS, "file")]
        vars_, ents = {}, []
        # 開いた 時の 幅：今の パスが 全部 見える 広さ（画面に 入る 範囲）
        import tkinter.font as tkfont
        fnt = tkfont.nametofont("TkTextFont"); zw = max(1, fnt.measure("0"))
        need = max(fnt.measure(r_[2] or "") for r_ in rows) // zw + 3
        wch = max(60, min(need, (self.c.r.winfo_screenwidth() - 420) // zw))
        d.columnconfigure(1, weight=1)
        d.resizable(True, False)

        def tip(en, v):
            """欄に マウスを 乗せたら 全文を 小さく 出す"""
            box = {}
            def show(_e):
                if not v.get():
                    return
                t = tk.Toplevel(d); t.overrideredirect(True)
                tk.Label(t, text=v.get(), bg="#2a2433", fg=TEXT, font=("BIZ UDPGothic", 9), padx=6, pady=2).pack()
                t.geometry(f"+{en.winfo_rootx()}+{en.winfo_rooty() + en.winfo_height() + 2}")
                box["t"] = t
            def hide(_e):
                if box.get("t"):
                    box.pop("t").destroy()
            en.bind("<Enter>", show)
            en.bind("<Leave>", hide)
        for i, (k, label, now, kind) in enumerate(rows):
            tk.Label(d, text=label, bg=PANE, fg=TEXT).grid(row=i, column=0, padx=10, pady=4, sticky="w")
            v = tk.StringVar(value=now)
            vars_[k] = v
            en = tk.Entry(d, textvariable=v, width=wch, bg="#15121c", fg=TEXT, insertbackground=TEXT, relief="flat")
            en.grid(row=i, column=1, padx=4, pady=4, sticky="ew")
            ents.append(en)
            tip(en, v)

            def pick(v=v, kind=kind):
                p = (filedialog.askdirectory(parent=d, initialdir=v.get() or None) if kind == "dir"
                     else filedialog.asksaveasfilename(parent=d, defaultextension=".json", filetypes=[("JSON", "*.json")],
                                                       initialfile="marks.json"))
                if p:
                    v.set(os.path.normpath(p))
                    d.after(1, lambda: [e.xview_moveto(1.0) for e in ents])
            tk.Button(d, text="選ぶ", command=pick, **BTN).grid(row=i, column=2, padx=(0, 10))
        tk.Label(d, text="保存先・一覧が空なら、見るフォルダの中（描いた絵・marks.json）", bg=PANE, fg=SUB).grid(row=3, column=0, columnspan=3, padx=10, sticky="w")

        def ok():
            cfg = {k: v.get().strip() for k, v in vars_.items()}
            self.apply_cfg(cfg)
            self.save_cfg(cfg)
            d.destroy()
        b = tk.Frame(d, bg=PANE)
        b.grid(row=4, column=0, columnspan=3, pady=10)
        tk.Button(b, text="保存", command=ok, bg=ACC, fg="#1a1424", relief="flat", padx=14).pack(side="left", padx=4)
        tk.Button(b, text="やめる", command=d.destroy, **BTN).pack(side="left", padx=4)
        d.update_idletasks()
        for e in ents:
            e.icursor("end"); e.xview_moveto(1.0)  # 末尾（ファイル名・フォルダ名の 側）を 見せる
        self.c.center(d)
        self.fdlg = d
        d.grab_set()

    def apply_cfg(self, cfg):
        self.cfg = dict(cfg)
        set_paths(cfg)
        self.known, self.pending, self.fresh = {}, {}, set()
        self.cur, self.hist, self.hpos = "", [], -1
        if self.on:
            self.set_on(True)
        self.show_state()

    def keep_poll(self):
        self.c.st["auto_poll"] = self.autopoll.get()
        self.c.save_st()
        self.show_state()

    def toggle(self, k):
        if k == "link":
            self.set_on(not self.on)
        elif k == "poll":
            self.autopoll.set(not self.autopoll.get())
            self.keep_poll()
        else:
            self.auto.set(not self.auto.get())
            self.keep_auto()

    def show_state(self):
        """帯の 印：緑の ●＝オン、灰の ○＝オフ（押すと 切りかわる）"""
        on_link = self.on
        rows = {
            "link": ("Claude 連携", on_link, "（フォルダ未設定）" if on_link and not ROOT else ""),
            "poll": ("自動更新", on_link and self.autopoll.get(), f"（{self.last}）" if on_link and self.autopoll.get() and self.last else ""),
            "auto": ("連番をつけて保存", on_link and self.auto.get(), ""),
        }
        for k, (name, on, extra) in rows.items():
            self.lab[k].config(text=f"{'●' if on else '○'} {name}：{'オン' if on else 'オフ'}{extra}",
                               fg="#7de08a" if on else SUB)

    def on_save(self, c):
        """連番をつけて保存が オンなら 名前を 聞かずに 保存して Claude へ。オフなら ふつうの 保存（False を 返す）"""
        if not (self.on and self.auto.get()):
            return False
        if not SAVE or not MARKS:
            c.flash("連携のフォルダが未設定（設定 → 連携のフォルダ）")
            return True
        if c.path and os.path.normcase(os.path.dirname(os.path.abspath(c.path))) == os.path.normcase(SAVE):
            # 自分で 描いた 絵の 続き：同じ ファイルに 上書きして、もう 一度 届ける（変わって いなくても 送れる：OK・合格だけの 時。12-10）
            cm = self.take_comment()
            if cm is None:
                return "cancel"
            c.composite(memos=True).save(c.path)
            self.add_mark(None, c.path, cm)
            c.write_done(c.path)
            return True
        if c.path and in_root(c.path):
            return self.save_mark()
        # 新しい キャンバス・ほかの 画像：保存先に 日時の 名前で
        d = SAVE
        os.makedirs(d, exist_ok=True)
        stem = datetime.datetime.now().strftime("%m%d_%H%M%S")
        path = os.path.join(d, stem + ".png")
        n = 2
        while os.path.exists(path):
            path = os.path.join(d, f"{stem}_{n}.png")
            n += 1
        cm = self.take_comment()
        if cm is None:
            return "cancel"
        c.composite(memos=True).save(path)
        self.add_mark(c.path, path, cm)
        c.write_done(path)
        return True

    @staticmethod
    def k(p):
        return os.path.normcase(os.path.abspath(p or ""))

    @staticmethod
    def read_marks():
        try:
            return json.load(open(MARKS, encoding="utf-8")) if MARKS and os.path.exists(MARKS) else []
        except Exception:
            return []

    @staticmethod
    def write_marks(marks):
        # 別の 名前に 書いてから 入れかえる（読む 側が 書きかけを 見ない）
        os.makedirs(os.path.dirname(MARKS), exist_ok=True)
        tmp = MARKS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(marks, f, ensure_ascii=False, indent=1)
        os.replace(tmp, MARKS)

    def leave_comment(self):
        """コメント欄に いれば 抜ける（一覧か 絵へ）"""
        if self.ctext.has_focus():
            set_ime(self.ctext, False)
            self.ctext.unfocus(self.lb if self.lb.winfo_ismapped() else self.c.cv)

    def send_now(self):
        """コメント欄の「送る」：保存（＝送る）と 同じ"""
        self.c.save()
        if self.ctext.has_focus():  # 本物の 入力欄から 窓の 鍵も 絵へ 移す
            self.ctext.unfocus(self.c.cv)
        self.c.cv.focus_force()

    def take_comment(self):
        """送る 時の コメント：下の 欄の 字（送ったら 空に する）。欄が 無ければ 窓で 聞く"""
        if not self.cbox.winfo_ismapped():
            return self.comment_dialog("送る")
        v = self.ctext.get()
        self.ctext.clear()
        return v

    def comment_dialog(self, title, text=""):
        """保存の「送る」コメント欄（メモと 同じ 部品）。やめたら None"""
        return self.c.text_dialog(title, text)

    @property
    def cdlg(self):
        return getattr(self.c, "tdlg", None)

    def edit_comment(self, path):
        """送った 後の コメントを 見る・直す（その 物の 最後の 行を 直す）"""
        marks = self.read_marks()
        key = lambda p: os.path.normcase(os.path.abspath(p or ""))
        hit = [m for m in marks if key(m.get("path")) == key(path)]
        if not hit:
            return
        m = hit[-1]
        no = m.get("no")
        v = self.comment_dialog(f"#{no} のコメント" if no else "コメント", m.get("comment", ""))
        if v is None or v == m.get("comment", ""):
            return
        m["comment"] = v
        m["edited"] = datetime.datetime.now().isoformat(timespec="seconds")
        self.write_marks(marks)
        try:
            self.dmt[self.k(os.path.dirname(MARKS))] = os.stat(os.path.dirname(MARKS)).st_mtime
        except OSError:
            pass
        self.fill()
        self.c.flash(f"#{no} のコメントを更新" if no else "コメントを更新")

    def add_mark(self, src, path, comment=""):
        marks = self.read_marks()
        rel = lambda p: os.path.relpath(p, ROOT).replace("\\", "/") if p and in_root(p) else p
        no = max([m.get("no") or 0 for m in marks] + [0]) + 1  # 通し 番号（閉じても 続きから。前の 行は no 無しでも よい）
        row = {"no": no, "src": rel(src), "mark": rel(path), "path": path, "comment": comment,
               "at": datetime.datetime.now().isoformat(timespec="seconds")}
        if getattr(self.c, "memos", None):  # メモ：番号・場所（画像の 点）・字
            row["memos"] = [{"n": m["n"], "x": m["x"], "y": m["y"], "text": m["text"]} for m in self.c.memos]
        marks.append(row)
        self.write_marks(marks)
        self.c.r.after(1, lambda: self.c.flash(f"#{no} を送信：{os.path.basename(path)}"))
        try:
            st = os.stat(path)
            self.known[path] = (st.st_mtime, st.st_size)
        except OSError:
            pass
        self.files = [f for f in scan(self.cur) if f[2] in self.known]
        for d in {os.path.dirname(path), os.path.dirname(MARKS)}:  # 自分で 書いた 所は ● に しない
            try:
                self.dmt[self.k(d)] = os.stat(d).st_mtime
            except OSError:
                pass
        self.fill()

    # ---- 印を 保存（元は 変えない） ----
    def save_mark(self):
        c = self.c
        if not c.path or not in_root(c.path):
            return False
        base, _ = os.path.splitext(c.path)
        n = 1
        while os.path.exists(f"{base}_印{n}.png"):
            n += 1
        path = f"{base}_印{n}.png"
        # （絵が 変わって いなくても 送れる：OK・合格だけを 送る 時。12-10 ケイさん）
        cm = self.take_comment()
        if cm is None:
            return "cancel"
        c.composite(memos=True).save(path)
        self.add_mark(c.path, path, cm)
        c.dirty = False
        c.update_title()
        return True

    # ---- 新しい 画像（今の 絵は 変えない） ----
    def poll(self):
        if self.on and self.autopoll.get() and not getattr(self.c, "drawing", False):
            self.check()
        self.c.r.after(POLL_MS, self.poll)

    def check(self, manual=False):
        """フォルダを 見て、増えた 物に「●」。manual は 待ちを 飛ばす（読めない 物は 出さない）"""
        if not self.on:
            return
        try:
            self.refresh_tree()
            now = scan(self.cur)
            new = []
            for m, s, p, _l in now:
                if self.known.get(p) == (m, s):
                    continue
                # 書き終わりを 待つ：大きさと 時刻が STABLE 秒 変わらず、画像として 最後まで 読める 時だけ 出す
                seen = self.pending.get(p)
                if seen is None or seen[0] != (m, s):
                    self.pending[p] = ((m, s), time.time())
                    if not manual:
                        continue
                elif time.time() - seen[1] < STABLE and not manual:
                    continue
                if not readable(p):
                    continue
                self.pending.pop(p, None)
                self.known[p] = (m, s)
                new.append(p)
            gone = set(self.known) - {f[2] for f in now}
            for p in gone:
                self.known.pop(p, None)
                self.fresh.discard(p)
            if new or gone or manual:
                self.files = [f for f in now if f[2] in self.known]
                self.fresh.update(p for p in new if p != self.c.path)
                self.fill()
            if new or (self.fresh_dirs - getattr(self, "told", set())):
                self.notify()
            self.told = set(self.fresh_dirs)
            self.last = time.strftime("%H:%M:%S")
            if manual:
                self.c.flash(f"更新：新着 {len(new)}")
        except Exception as ex:
            self.last = f"失敗 {ex}"[:30]
        self.show_state()

    def notify(self):
        r = self.c.r
        if r.state() == "withdrawn" and self.shown:
            r.iconify()
        try:
            ctypes.windll.user32.FlashWindow(ctypes.windll.user32.GetParent(r.winfo_id()), True)
        except Exception:
            pass

    # ---- Claude と 一緒に 出る・隠れる ----
    def watch_claude(self):
        if self.on and not getattr(self.c, "drawing", False):
            now = self.claude_now
            if now and self.shown is False:
                self.c.r.deiconify()
            elif not now and self.shown:
                self.c.r.withdraw()
            self.shown = now
        self.c.r.after(CLAUDE_MS, self.watch_claude)
