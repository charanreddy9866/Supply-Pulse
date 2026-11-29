import { useEffect, useRef, useState } from "react";
import type { LiveEvent } from "./api";

/**
 * Keeps a WebSocket open to /ws with automatic reconnect + keepalive.
 * `onEvent` is called for every live event (inventory/forecast/alert changes).
 */
export function useLive(onEvent: (e: LiveEvent) => void) {
  const [connected, setConnected] = useState(false);
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry = 0;
    let closed = false;
    let ping: number | undefined;
    let timer: number | undefined;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws`);
      ws.onopen = () => {
        retry = 0;
        setConnected(true);
        ping = window.setInterval(() => ws?.readyState === 1 && ws.send("ping"), 20000);
      };
      ws.onmessage = (m) => handler.current(JSON.parse(m.data) as LiveEvent);
      ws.onclose = () => {
        setConnected(false);
        window.clearInterval(ping);
        if (!closed) timer = window.setTimeout(connect, Math.min(1000 * 2 ** retry++, 15000));
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      window.clearInterval(ping);
      ws?.close();
    };
  }, []);

  return connected;
}
