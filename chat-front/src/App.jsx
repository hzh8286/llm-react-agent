import { useState, useRef, useEffect } from "react";

const API_URL = "http://127.0.0.1:8001/chat/stream";

export default function App() {
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function send() {
    const text = input.trim();
    if (!text || loading) return;
    setInput("");
    setLoading(true);

    const history = [...messages, { role: "user", content: text }];
    setMessages([...history, { role: "assistant", content: "" }]);

    try {
      const resp = await fetch(API_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: history.map((m) => ({ role: m.role, content: m.content })),
        }),
      });
      if (!resp.ok) throw new Error("HTTP " + resp.status);

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      let full = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split("\n\n");
        buffer = parts.pop();

        for (const part of parts) {
          const line = part.trim();
          if (!line.startsWith("data:")) continue;
          const data = line.slice(5).trim();
          if (!data || data === "[DONE]") continue;
          try {
            const obj = JSON.parse(data);
            if (obj.t) {
              full += obj.t;
              setMessages((prev) => {
                const next = [...prev];
                next[next.length - 1] = { role: "assistant", content: full };
                return next;
              });
            }
          } catch (e) {}
        }
      }
    } catch (err) {
      setMessages((prev) => {
        const next = [...prev];
        next[next.length - 1] = { role: "assistant", content: "请求失败：" + err.message };
        return next;
      });
    } finally {
      setLoading(false);
    }
  }

  return (
    <div style={styles.page}>
      <div style={styles.header}>ReAct 智能体</div>

      <div style={styles.list}>
        {messages.map((m, i) => (
          <div
            key={i}
            style={m.role === "user" ? styles.userRow : styles.aiRow}
          >
            <div style={m.role === "user" ? styles.userBubble : styles.aiBubble}>
              {m.content || "…"}
            </div>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      <div style={styles.inputBar}>
        <textarea
          style={styles.textarea}
          value={input}
          placeholder="输入内容，Enter 发送"
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
        />
        <button style={styles.button} onClick={send} disabled={loading}>
          {loading ? "生成中" : "发送"}
        </button>
      </div>
    </div>
  );
}

const styles = {
  page: {
    height: "100vh",
    display: "flex",
    flexDirection: "column",
    background: "#f5f6f8",
    fontFamily: "system-ui, sans-serif",
  },
  header: {
    padding: "14px 20px",
    background: "#fff",
    borderBottom: "1px solid #e5e6eb",
    fontWeight: 600,
  },
  list: { flex: 1, overflowY: "auto", padding: 16 },
  userRow: { display: "flex", justifyContent: "flex-end", margin: "8px 0" },
  aiRow: { display: "flex", justifyContent: "flex-start", margin: "8px 0" },
  userBubble: {
    maxWidth: "70%",
    padding: "10px 14px",
    borderRadius: 12,
    background: "#1664ff",
    color: "#fff",
    whiteSpace: "pre-wrap",
    lineHeight: 1.6,
  },
  aiBubble: {
    maxWidth: "70%",
    padding: "10px 14px",
    borderRadius: 12,
    background: "#fff",
    color: "#1d2129",
    whiteSpace: "pre-wrap",
    lineHeight: 1.6,
  },
  inputBar: {
    display: "flex",
    gap: 8,
    padding: 12,
    background: "#fff",
    borderTop: "1px solid #e5e6eb",
  },
  textarea: {
    flex: 1,
    height: 60,
    padding: 8,
    resize: "none",
    borderRadius: 8,
    border: "1px solid #dcdfe6",
    fontFamily: "inherit",
  },
  button: {
    width: 88,
    border: "none",
    borderRadius: 8,
    background: "#1664ff",
    color: "#fff",
    cursor: "pointer",
    fontSize: 15,
  },
};
