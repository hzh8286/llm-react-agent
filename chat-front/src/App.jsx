import { useEffect, useRef, useState, useCallback } from "react";
import { api, streamChat, tokenStore } from "./api";
import "./App.css";

/* ---------------- 轻量 Markdown 渲染（先转义防 XSS，再做有限替换） ---------------- */
function escapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function inlineMd(s) {
  return escapeHtml(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
}

function renderMarkdown(text) {
  const lines = String(text || "").replace(/\r/g, "").split("\n");
  let html = "";
  let listType = null;

  const closeList = () => {
    if (listType) {
      html += `</${listType}>`;
      listType = null;
    }
  };

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      closeList();
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    const ul = line.match(/^[-*]\s+(.*)$/);
    const ol = line.match(/^\d+[.、]\s+(.*)$/);
    if (heading) {
      closeList();
      const level = heading[1].length;
      html += `<h${level}>${inlineMd(heading[2])}</h${level}>`;
    } else if (ul) {
      if (listType !== "ul") {
        closeList();
        html += "<ul>";
        listType = "ul";
      }
      html += `<li>${inlineMd(ul[1])}</li>`;
    } else if (ol) {
      if (listType !== "ol") {
        closeList();
        html += "<ol>";
        listType = "ol";
      }
      html += `<li>${inlineMd(ol[1])}</li>`;
    } else if (/^(-{3,}|_{3,})$/.test(line)) {
      closeList();
      html += "<hr/>";
    } else {
      closeList();
      html += `<p>${inlineMd(line)}</p>`;
    }
  }
  closeList();
  return html;
}

/* ---------------- 登录 / 注册 ---------------- */
function AuthPage({ onLogin }) {
  const [mode, setMode] = useState("login");
  const [form, setForm] = useState({
    username: "",
    password: "",
    display_name: "",
    dept: "研发",
  });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  async function submit(e) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const data =
        mode === "login"
          ? await api.login(form.username, form.password)
          : await api.register(form);
      tokenStore.set(data.access_token, data.user);
      onLogin(data.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-wrap">
      <form className="auth-card" onSubmit={submit}>
        <div className="auth-title">企业制度知识库</div>
        <div className="auth-sub">RAG 智能问答平台 · 请登录</div>

        <input className="input" placeholder="用户名" value={form.username} onChange={set("username")} />
        <input
          className="input"
          type="password"
          placeholder="密码"
          value={form.password}
          onChange={set("password")}
        />
        {mode === "register" && (
          <>
            <input
              className="input"
              placeholder="昵称（可选）"
              value={form.display_name}
              onChange={set("display_name")}
            />
            <input className="input" placeholder="部门，如 研发 / 财务" value={form.dept} onChange={set("dept")} />
          </>
        )}

        {error && <div className="form-error">{error}</div>}
        <button className="btn primary block" disabled={loading}>
          {loading ? "请稍候…" : mode === "login" ? "登录" : "注册并登录"}
        </button>
        <div className="auth-switch" onClick={() => setMode(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "没有账号？注册" : "已有账号？返回登录"}
        </div>
        <div className="auth-hint">演示账号 admin/admin123（管理员）、employee/employee123（研发员工）</div>
      </form>
    </div>
  );
}

/* ---------------- 问答页 ---------------- */
function ChatPanel({ kbId, kbs }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [convId, setConvId] = useState(null);
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    setMessages([]);
    setConvId(null);
  }, [kbId]);

  function newConversation() {
    setMessages([]);
    setConvId(null);
  }

  async function send() {
    const text = input.trim();
    if (!text || loading || !kbId) return;
    setInput("");
    setLoading(true);

    setMessages((prev) => [
      ...prev,
      { role: "user", content: text },
      { role: "assistant", content: "", citations: [], pending: true },
    ]);

    const patchLast = (patch) =>
      setMessages((prev) => {
        const next = [...prev];
        const idx = next.length - 1;
        next[idx] = { ...next[idx], ...patch };
        return next;
      });
    const appendDelta = (piece) =>
      setMessages((prev) => {
        const next = [...prev];
        const idx = next.length - 1;
        next[idx] = { ...next[idx], content: next[idx].content + piece, pending: false };
        return next;
      });

    try {
      await streamChat({
        kbId,
        message: text,
        conversationId: convId,
        onEvent: (ev) => {
          if (ev.type === "meta" && ev.conversation_id) {
            setConvId(ev.conversation_id);
          } else if (ev.type === "citations") {
            patchLast({ citations: ev.items || [] });
          } else if (ev.type === "delta") {
            appendDelta(ev.text);
          } else if (ev.type === "error") {
            patchLast({ content: ev.message || "服务异常", pending: false, error: true });
          } else if (ev.type === "done") {
            patchLast({ pending: false });
          }
        },
      });
    } catch (err) {
      patchLast({ content: "请求失败：" + err.message, pending: false, error: true });
    } finally {
      setLoading(false);
    }
  }

  const kbName = kbs.find((k) => k.id === kbId)?.name || "";

  return (
    <div className="chat-layout">
      <div className="chat-topbar">
        <span className="chat-kb-name">{kbName}</span>
        <button className="btn ghost" onClick={newConversation}>
          新会话
        </button>
      </div>
      <div className="msg-list">
        {messages.length === 0 && (
          <div className="empty-tip">
            <div className="empty-title">向制度知识库提问</div>
            <div>例如：工作满 10 年年假有几天？去上海出差住宿标准是多少？</div>
            <div className="empty-sub">回答仅依据已入库制度，并标注来源；资料不足时会明确说明。</div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={m.role === "user" ? "row user" : "row ai"}>
            <div className={m.role === "user" ? "bubble user" : "bubble ai"}>
              {m.content ? (
                <div
                  className="content md"
                  dangerouslySetInnerHTML={{ __html: renderMarkdown(m.content) }}
                />
              ) : (
                <div className="content">{m.pending ? "正在检索与生成…" : ""}</div>
              )}
              {m.citations?.length > 0 && (
                <div className="citations">
                  <div className="cite-title">参考来源：</div>
                  {m.citations.map((c, j) => (
                    <span className="cite-chip" key={j} title={c.snippet}>
                      [{j + 1}] {c.filename} · 第{(c.chunk_index || 0) + 1}段 · 相关度 {c.score}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="input-bar">
        <textarea
          className="chat-input"
          value={input}
          placeholder={kbId ? "输入问题，Enter 发送，Shift+Enter 换行" : "请先选择一个知识库"}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
        />
        <button className="btn primary" onClick={send} disabled={loading || !kbId}>
          {loading ? "生成中" : "发送"}
        </button>
      </div>
    </div>
  );
}

/* ---------------- 文档管理页 ---------------- */
const STATUS_MAP = {
  ready: { text: "已就绪", cls: "ok" },
  processing: { text: "解析中", cls: "run" },
  pending: { text: "排队中", cls: "wait" },
  failed: { text: "失败", cls: "fail" },
  superseded: { text: "已被新版本替代", cls: "off" },
};

function DocsPanel({ kbId, refreshKey, isAdmin }) {
  const [docs, setDocs] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [msg, setMsg] = useState("");
  const [msgKind, setMsgKind] = useState("info");
  const fileRef = useRef(null);

  const load = useCallback(async () => {
    if (!kbId) return;
    try {
      setDocs(await api.listDocs(kbId));
    } catch (e) {
      setMsg(e.message);
    }
  }, [kbId]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  useEffect(() => {
    const timer = setInterval(() => {
      if (docs.some((d) => ["pending", "processing"].includes(d.status))) load();
    }, 3000);
    return () => clearInterval(timer);
  }, [docs, load]);

  // 成功提示 6 秒后自动消失；错误提示保留，直到下一次操作
  useEffect(() => {
    if (!msg || msgKind === "error") return undefined;
    const t = setTimeout(() => setMsg(""), 6000);
    return () => clearTimeout(t);
  }, [msg, msgKind]);

  async function onUpload(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setMsg("");
    setMsgKind("info");
    try {
      const res = await api.uploadDoc(kbId, file);
      setMsgKind("info");
      setMsg(res.duplicated ? "该文档内容已存在，已跳过" : "已上传，正在后台解析入库，完成后状态会自动刷新");
      await load();
    } catch (err) {
      setMsgKind("error");
      setMsg("上传失败：" + err.message);
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function retry(id) {
    try {
      await api.retryDoc(id);
      await load();
    } catch (err) {
      setMsgKind("error");
      setMsg("重试失败：" + err.message);
    }
  }

  async function remove(doc) {
    if (!window.confirm(`确定删除「${doc.filename}」吗？\n其分块与向量将一并删除，且不可恢复。`)) return;
    try {
      await api.deleteDoc(doc.id);
      setMsgKind("info");
      setMsg(`已删除：${doc.filename}`);
      await load();
    } catch (err) {
      setMsgKind("error");
      setMsg("删除失败：" + err.message);
    }
  }

  return (
    <div className="panel">
      <div className="panel-bar">
        <div>
          <div className="panel-title">文档管理</div>
          <div className="panel-sub">支持 PDF / Word / TXT / Markdown，单文件 ≤ 20MB，自动解析、分块、向量化</div>
        </div>
        {isAdmin && (
          <div>
            <input ref={fileRef} type="file" accept=".pdf,.docx,.txt,.md" hidden onChange={onUpload} />
            <button className="btn primary" disabled={uploading || !kbId} onClick={() => fileRef.current?.click()}>
              {uploading ? "上传中…" : "上传文档"}
            </button>
          </div>
        )}
      </div>
      {msg && <div className={`form-tip${msgKind === "error" ? " error" : ""}`}>{msg}</div>}
      <table className="table">
        <thead>
          <tr>
            <th>文件名</th>
            <th>版本</th>
            <th>状态</th>
            <th>分块数</th>
            <th>字符数</th>
            {isAdmin && <th>操作</th>}
          </tr>
        </thead>
        <tbody>
          {docs.map((d) => {
            const st = STATUS_MAP[d.status] || { text: d.status, cls: "wait" };
            return (
              <tr key={d.id}>
                <td className="ellipsis" title={d.error || d.filename}>
                  {d.filename}
                  {d.status === "failed" && d.error && <div className="row-error">{d.error}</div>}
                </td>
                <td>v{d.version}</td>
                <td>
                  <span className={`badge ${st.cls}`}>{st.text}</span>
                </td>
                <td>{d.chunk_count}</td>
                <td>{d.char_count}</td>
                {isAdmin && (
                  <td>
                    <div className="row-actions">
                      {d.status === "failed" && (
                        <button className="btn small" onClick={() => retry(d.id)}>
                          重试
                        </button>
                      )}
                      {!["pending", "processing"].includes(d.status) && (
                        <button className="btn small danger" onClick={() => remove(d)}>
                          删除
                        </button>
                      )}
                    </div>
                  </td>
                )}
              </tr>
            );
          })}
          {docs.length === 0 && (
            <tr>
              <td colSpan={isAdmin ? 6 : 5} className="empty-cell">
                {isAdmin ? "暂无文档，点击右上角上传" : "暂无文档"}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

/* ---------------- 知识库页 ---------------- */
function KbPanel({ kbs, isAdmin, onCreate }) {
  const [name, setName] = useState("");
  const [dept, setDept] = useState("");
  const [desc, setDesc] = useState("");
  const [error, setError] = useState("");

  async function create() {
    setError("");
    try {
      await onCreate({ name, description: desc, allowed_dept: dept });
      setName("");
      setDept("");
      setDesc("");
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <div className="panel">
      <div className="panel-bar">
        <div>
          <div className="panel-title">知识库与部门权限</div>
          <div className="panel-sub">allowed_dept 为空表示全员可见，否则仅该部门与管理员可检索</div>
        </div>
      </div>
      <div className="kb-grid">
        {kbs.map((k) => (
          <div className="kb-card" key={k.id}>
            <div className="kb-name">{k.name}</div>
            <div className="kb-desc">{k.description || "暂无描述"}</div>
            <span className={`badge ${k.allowed_dept ? "dept" : "ok"}`}>
              {k.allowed_dept ? `仅 ${k.allowed_dept} 部门` : "全员可见"}
            </span>
          </div>
        ))}
      </div>
      {isAdmin && (
        <div className="create-box">
          <div className="panel-title">新建知识库（管理员）</div>
          <div className="form-row">
            <input className="input" placeholder="名称" value={name} onChange={(e) => setName(e.target.value)} />
            <input
              className="input"
              placeholder="可见部门，留空=全员"
              value={dept}
              onChange={(e) => setDept(e.target.value)}
            />
          </div>
          <textarea
            className="input"
            placeholder="描述"
            value={desc}
            onChange={(e) => setDesc(e.target.value)}
          />
          {error && <div className="form-error">{error}</div>}
          <button className="btn primary" onClick={create}>
            创建
          </button>
        </div>
      )}
    </div>
  );
}

/* ---------------- 主框架 ---------------- */
export default function App() {
  const [user, setUser] = useState(tokenStore.getUser());
  const [kbs, setKbs] = useState([]);
  const [kbId, setKbId] = useState(null);
  const [tab, setTab] = useState("chat");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    if (!user) return;
    api
      .listKbs()
      .then((list) => {
        setKbs(list);
        if (list.length && !kbId) setKbId(list[0].id);
      })
      .catch(() => tokenStore.clear());
  }, [user]);

  if (!user) return <AuthPage onLogin={setUser} />;

  function logout() {
    tokenStore.clear();
    setUser(null);
  }

  async function createKb(payload) {
    await api.createKb(payload);
    const list = await api.listKbs();
    setKbs(list);
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="logo">制度知识库</div>
        <nav>
          <div className={`nav-item ${tab === "chat" ? "active" : ""}`} onClick={() => setTab("chat")}>
            智能问答
          </div>
          <div className={`nav-item ${tab === "docs" ? "active" : ""}`} onClick={() => setTab("docs")}>
            文档管理
          </div>
          <div className={`nav-item ${tab === "kb" ? "active" : ""}`} onClick={() => setTab("kb")}>
            知识库权限
          </div>
        </nav>
        <div className="side-foot">
          <div className="user-name">{user.display_name || user.username}</div>
          <div className="user-meta">
            {user.dept} · {user.role === "admin" ? "管理员" : "员工"}
          </div>
          <div className="logout" onClick={logout}>
            退出登录
          </div>
        </div>
      </aside>

      <main className="main">
        <div className="kb-selector">
          <select className="select" value={kbId || ""} onChange={(e) => setKbId(Number(e.target.value))}>
            {kbs.map((k) => (
              <option key={k.id} value={k.id}>
                {k.name}
                {k.allowed_dept ? `（${k.allowed_dept}）` : ""}
              </option>
            ))}
          </select>
          <button className="btn ghost small" onClick={() => setRefreshKey((x) => x + 1)}>
            刷新
          </button>
        </div>

        {tab === "chat" && <ChatPanel kbId={kbId} kbs={kbs} />}
        {tab === "docs" && (
          <DocsPanel kbId={kbId} refreshKey={refreshKey} isAdmin={user.role === "admin"} />
        )}
        {tab === "kb" && <KbPanel kbs={kbs} isAdmin={user.role === "admin"} onCreate={createKb} />}
      </main>
    </div>
  );
}
