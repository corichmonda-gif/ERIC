import { useEffect, useMemo, useRef, useState } from "react";

const WS_URL = "ws://localhost:8765/ui";

export default function App() {
  const [status, setStatus] = useState("disconnected");
  const [partials, setPartials] = useState([]);
  const [finals, setFinals] = useState([]);
  const [suggestions, setSuggestions] = useState([]);
  const wsRef = useRef(null);

  useEffect(() => {
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => setStatus("connected");
    ws.onclose = () => setStatus("disconnected");
    ws.onerror = () => setStatus("error");

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        // { type: 'transcript' | 'suggestions' | 'error', ... }
        if (msg.type === "transcript") {
          if (msg.final) {
            setFinals((list) => [...list, { text: msg.text, at: msg.at }]);
            setPartials([]); // clear partials when final lands
          } else if (msg.text) {
            setPartials((list) => {
              const next = [...list, msg.text];
              // keep last few partials to avoid scroll spam
              return next.slice(-5);
            });
          }
        } else if (msg.type === "suggestions") {
          setSuggestions((list) => [
            {
              forText: msg.for,
              answer: msg.answer,
              at: msg.at,
              sources: msg.sources || [],
            },
            ...list,
          ]);
        }
      } catch (e) {
        console.error("bad UI msg", e);
      }
    };

    return () => ws.close();
  }, []);

  const lastPartial = useMemo(
    () => (partials.length ? partials[partials.length - 1] : ""),
    [partials]
  );

  return (
    <div style={{ fontFamily: "Inter, system-ui, sans-serif", padding: 16, maxWidth: 960, margin: "0 auto" }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <h1 style={{ fontSize: 24, fontWeight: 700 }}>ERIC — Live Call Debugger</h1>
        <span>WS: <b>{status}</b></span>
      </header>

      <section style={{ marginTop: 16, padding: 12, border: "1px solid #ddd", borderRadius: 12 }}>
        <h2 style={{ marginTop: 0, fontSize: 18 }}>Live Transcript</h2>
        <div style={{ color: "#666", fontStyle: "italic", minHeight: 24 }}>
          {lastPartial ? `… ${lastPartial}` : "waiting for speech…"}
        </div>
        <div style={{ marginTop: 8, maxHeight: 160, overflowY: "auto" }}>
          {finals.map((f, i) => (
            <div key={i} style={{ padding: "6px 0", borderBottom: "1px dashed #eee" }}>
              <span style={{ color: "#999", marginRight: 8 }}>{new Date(f.at).toLocaleTimeString()}</span>
              {f.text}
            </div>
          ))}
        </div>
      </section>

      <section style={{ marginTop: 16, padding: 12, border: "1px solid #ddd", borderRadius: 12 }}>
        <h2 style={{ marginTop: 0, fontSize: 18 }}>ERIC Suggestions</h2>
        {!suggestions.length && <div style={{ color: "#666" }}>No suggestions yet.</div>}
        {suggestions.map((s, i) => (
          <div key={i} style={{ padding: 12, border: "1px solid #eee", borderRadius: 10, marginBottom: 12 }}>
            <div style={{ fontSize: 12, color: "#777" }}>
              {new Date(s.at).toLocaleTimeString()} — based on: <i>{s.forText}</i>
            </div>
            <pre style={{ whiteSpace: "pre-wrap", marginTop: 8 }}>{s.answer}</pre>
            {!!s.sources?.length && (
              <details style={{ marginTop: 6 }}>
                <summary>sources</summary>
                <pre style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(s.sources, null, 2)}</pre>
              </details>
            )}
          </div>
        ))}
      </section>
    </div>
  );
}
