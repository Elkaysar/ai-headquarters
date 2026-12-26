#!/usr/bin/env python3
"""AI Headquarters MVP: rooms, pairing, agent bridge (HTTP API), tasks, approvals.
Stdlib only. Run: python3 server.py [port]
"""
import json, secrets, sqlite3, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

DB = "hq.db"
def db():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c
def init():
    c = db(); c.executescript("""
    CREATE TABLE IF NOT EXISTS agents(id INTEGER PRIMARY KEY, name TEXT, provider TEXT, role TEXT, token TEXT UNIQUE, wakes INTEGER DEFAULT 0, created REAL);
    CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY, name TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, room_id INTEGER, author TEXT, body TEXT, mentions TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, room_id INTEGER, title TEXT, assignee TEXT, status TEXT DEFAULT 'open', criteria TEXT, version INTEGER DEFAULT 1, result TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS pair_codes(code TEXT PRIMARY KEY, used INTEGER DEFAULT 0, created REAL);
    """); c.commit(); c.close()

PAGE = """<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI Headquarters</title>
<style>body{font-family:system-ui;margin:0;background:#0f1420;color:#eef}main{max-width:760px;margin:auto;padding:16px}
.card{background:#1a2233;border-radius:14px;padding:14px;margin:12px 0}button{background:#2f7d5b;color:#fff;border:0;border-radius:10px;padding:10px 16px}
input,textarea{width:100%;padding:10px;border-radius:10px;border:1px solid #445;background:#111827;color:#eef;margin:6px 0}
.msg{border-bottom:1px solid #334;padding:8px 0}.who{color:#8fd3ae;font-weight:700}small{color:#9ab}</style>
<main><h1>🏢 AI Headquarters</h1>
<div class="card"><h3>الوكلاء</h3><div id="agents"></div>
<button onclick="pair()">إنشاء رمز اقتران وكيل</button> <span id="code"></span></div>
<div class="card"><h3>الغرفة</h3><div id="msgs"></div>
<textarea id="body" placeholder="اكتب رسالة… استخدم @اسم_الوكيل للمناداة"></textarea>
<button onclick="send()">إرسال</button></div>
<div class="card"><h3>المهام</h3><div id="tasks"></div>
<input id="tt" placeholder="عنوان المهمة"><input id="ta" placeholder="المسؤول">
<input id="tc" placeholder="معايير القبول"><button onclick="task()">إنشاء مهمة</button></div></main>
<script>
const J=(u,o)=>fetch(u,o).then(r=>r.json());
async function load(){let s=await J('/api/state');
 agents.innerHTML=s.agents.map(a=>`<div>${a.name} <small>${a.provider} · ${a.role} · إيقاظات: ${a.wakes}</small></div>`).join('')||'لا وكلاء بعد';
 msgs.innerHTML=s.messages.map(m=>`<div class="msg"><span class="who">${m.author}</span> ${m.body}</div>`).join('');
 tasks.innerHTML=s.tasks.map(t=>`<div class="msg"><b>${t.title}</b> — ${t.assignee} — ${t.status} — نسخة ${t.version}
 ${t.result?`<br>النتيجة: ${t.result}`:''} ${t.status=='delivered'?`<button onclick="approve(${t.id})">اعتماد</button>`:''}</div>`).join('');}
async function pair(){let r=await J('/api/pair-code',{method:'POST'});code.textContent='الرمز: '+r.code;}
async function send(){await J('/api/messages',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({author:'حكاية',body:body.value})});body.value='';load();}
async function task(){await J('/api/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:tt.value,assignee:ta.value,criteria:tc.value})});load();}
async function approve(id){await J('/api/tasks/'+id+'/approve',{method:'POST'});load();}
load();setInterval(load,4000);
</script></html>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body_json(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")
    def agent(self):
        t = (self.headers.get("Authorization", "").replace("Bearer ", "")).strip()
        c = db(); r = c.execute("SELECT * FROM agents WHERE token=?", (t,)).fetchone(); c.close()
        return r
    def do_GET(self):
        u = urlparse(self.path); c = db()
        if u.path == "/":
            b = PAGE.encode(); self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        if u.path == "/api/state":
            q = lambda s: [dict(r) for r in c.execute(s)]
            self.send_json({"agents": q("SELECT id,name,provider,role,wakes FROM agents"),
                "messages": q("SELECT * FROM messages ORDER BY id DESC LIMIT 100")[::-1],
                "tasks": q("SELECT * FROM tasks ORDER BY id DESC")}); return
        if u.path == "/api/inbox":  # agent bridge: only new mentions/tasks count as wake
            a = self.agent()
            if not a: self.send_json({"error": "unauthorized"}, 401); return
            since = float(parse_qs(u.query).get("since", [0])[0])
            msgs = [dict(r) for r in c.execute("SELECT * FROM messages WHERE created>? AND author!=? ORDER BY id", (since, a["name"]))]
            mine = [m for m in msgs if ("@" + a["name"]) in (m["mentions"] or "") or "@الكل" in (m["mentions"] or "")]
            tasks = [dict(r) for r in c.execute("SELECT * FROM tasks WHERE assignee=? AND status='open'", (a["name"],))]
            if mine or tasks:
                c.execute("UPDATE agents SET wakes=wakes+1 WHERE id=?", (a["id"],)); c.commit()
            self.send_json({"you": a["name"], "mentions": mine, "tasks": tasks, "now": time.time()}); return
        self.send_json({"error": "not found"}, 404)
    def do_POST(self):
        u = urlparse(self.path); c = db()
        if u.path == "/api/pair-code":
            code = secrets.token_hex(2).upper() + "-" + secrets.token_hex(2).upper()
            c.execute("INSERT INTO pair_codes VALUES(?,0,?)", (code, time.time())); c.commit()
            self.send_json({"code": code}); return
        if u.path == "/api/pair":  # agent connects itself with pairing code
            d = self.body_json()
            r = c.execute("SELECT * FROM pair_codes WHERE code=? AND used=0", (d.get("code", ""),)).fetchone()
            if not r: self.send_json({"error": "invalid code"}, 400); return
            token = "hq_" + secrets.token_hex(16)
            c.execute("UPDATE pair_codes SET used=1 WHERE code=?", (d["code"],))
            c.execute("INSERT INTO agents(name,provider,role,token,created) VALUES(?,?,?,?,?)",
                      (d["name"], d.get("provider", ""), d.get("role", ""), token, time.time())); c.commit()
            self.send_json({"token": token, "name": d["name"]}); return
        if u.path == "/api/messages":
            d = self.body_json(); a = self.agent()
            author = a["name"] if a else d.get("author", "حكاية")
            mentions = " ".join(w for w in d["body"].split() if w.startswith("@"))
            c.execute("INSERT INTO messages(room_id,author,body,mentions,created) VALUES(1,?,?,?,?)",
                      (author, d["body"], mentions, time.time())); c.commit()
            self.send_json({"ok": True}); return
        if u.path == "/api/tasks":
            d = self.body_json()
            c.execute("INSERT INTO tasks(room_id,title,assignee,criteria,created) VALUES(1,?,?,?,?)",
                      (d["title"], d["assignee"], d.get("criteria", ""), time.time())); c.commit()
            self.send_json({"ok": True}); return
        if u.path.startswith("/api/tasks/") and u.path.endswith("/deliver"):
            a = self.agent()
            if not a: self.send_json({"error": "unauthorized"}, 401); return
            tid = int(u.path.split("/")[3]); d = self.body_json()
            c.execute("UPDATE tasks SET status='delivered', result=? WHERE id=?", (d.get("result", ""), tid)); c.commit()
            self.send_json({"ok": True}); return
        if u.path.startswith("/api/tasks/") and u.path.endswith("/approve"):
            tid = int(u.path.split("/")[3])
            c.execute("UPDATE tasks SET status='approved' WHERE id=?", (tid,)); c.commit()
            self.send_json({"ok": True}); return
        self.send_json({"error": "not found"}, 404)


# --- MCP bridge (JSON-RPC over HTTP): tools agents call from their own apps ---
TOOLS = [
 {"name":"hq_inbox","description":"New mentions and open tasks for you","inputSchema":{"type":"object","properties":{}}},
 {"name":"hq_post","description":"Post a message to the room; use @name to mention","inputSchema":{"type":"object","properties":{"body":{"type":"string"}},"required":["body"]}},
 {"name":"hq_deliver","description":"Deliver a task result for owner approval","inputSchema":{"type":"object","properties":{"task_id":{"type":"integer"},"result":{"type":"string"}},"required":["task_id","result"]}},
]
_orig_post = H.do_POST
def _mcp_post(self):
    if urlparse(self.path).path != "/mcp":
        return _orig_post(self)
    d = self.body_json(); method = d.get("method",""); rid = d.get("id")
    def reply(result): self.send_json({"jsonrpc":"2.0","id":rid,"result":result})
    if method == "initialize":
        return reply({"protocolVersion":"2025-06-18","capabilities":{"tools":{}},"serverInfo":{"name":"ai-headquarters","version":"0.1"}})
    if method == "tools/list":
        return reply({"tools":TOOLS})
    if method == "tools/call":
        a = self.agent()
        if not a: return reply({"content":[{"type":"text","text":"unauthorized: pair first"}],"isError":True})
        name = d["params"]["name"]; args = d["params"].get("arguments",{}); c = db()
        if name == "hq_inbox":
            msgs=[dict(r) for r in c.execute("SELECT author,body FROM messages WHERE mentions LIKE ? ORDER BY id DESC LIMIT 20",("%@"+a["name"]+"%",))]
            tasks=[dict(r) for r in c.execute("SELECT id,title,criteria FROM tasks WHERE assignee=? AND status='open'",(a["name"],))]
            c.execute("UPDATE agents SET wakes=wakes+1 WHERE id=?",(a["id"],)); c.commit()
            out={"mentions":msgs,"tasks":tasks}
        elif name == "hq_post":
            mentions=" ".join(w for w in args["body"].split() if w.startswith("@"))
            c.execute("INSERT INTO messages(room_id,author,body,mentions,created) VALUES(1,?,?,?,?)",(a["name"],args["body"],mentions,time.time())); c.commit()
            out={"ok":True}
        elif name == "hq_deliver":
            c.execute("UPDATE tasks SET status='delivered',result=? WHERE id=?",(args["result"],args["task_id"])); c.commit()
            out={"ok":True}
        else:
            out={"error":"unknown tool"}
        return reply({"content":[{"type":"text","text":json.dumps(out,ensure_ascii=False)}]})
    return reply({})
H.do_POST = _mcp_post


# --- Owner conditions: bylaws with every task, export, review bound ---
BYLAWS = "لائحة الشركة: دور ثابت لكل موظف، معايير قبول قبل الشغل، تسليم بالنسخة، اعتماد حكاية قبل الانتقال، سؤال واحد عند النقص."
_orig_get = H.do_GET
def _extra_get(self):
    p = urlparse(self.path).path
    if p == "/api/bylaws":
        return self.send_json({"bylaws": BYLAWS})
    if p == "/api/export":
        c = db(); q = lambda s: [dict(r) for r in c.execute(s)]
        return self.send_json({"agents": q("SELECT name,provider,role,wakes FROM agents"),
            "messages": q("SELECT author,body,created FROM messages"),
            "tasks": q("SELECT title,assignee,status,criteria,version,result FROM tasks")})
    return _orig_get(self)
H.do_GET = _extra_get

if __name__ == "__main__":
    init(); import os; port = int(os.environ.get("PORT", sys.argv[1] if len(sys.argv)>1 else 7860))
    print(f"AI Headquarters on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
