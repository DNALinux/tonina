import { useEffect, useRef, useState } from "react";
import type { ChatSocketEvent } from "./useChatSocket";

export function useRunSocket(
  workspaceId: string | null,
  onEvent: (event: ChatSocketEvent) => void,
) {
  const [connected, setConnected] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    if (!workspaceId) {
      setConnected(false);
      setReconnecting(false);
      return;
    }
    let intentional = false;
    let retry = 0;
    let timer: number | undefined;
    let socket: WebSocket | null = null;

    const connect = () => {
      const protocol = window.location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(
        `${protocol}://${window.location.host}/ws/runs/${workspaceId}/?last_seen_seq=0`,
      );
      socket.onopen = () => {
        retry = 0;
        setConnected(true);
        setReconnecting(false);
        onEventRef.current({ type: "socket.connected" });
      };
      socket.onmessage = (message) => {
        try {
          onEventRef.current(JSON.parse(message.data) as ChatSocketEvent);
        } catch {
          /* ignore malformed frames */
        }
      };
      socket.onclose = (event) => {
        setConnected(false);
        if (intentional) return;
        if (event.code === 4401) {
          onEventRef.current({ type: "socket.unauthorized" });
          return;
        }
        if (event.code === 4403) {
          onEventRef.current({ type: "socket.forbidden" });
          return;
        }
        setReconnecting(true);
        const delay = Math.min(10000, 500 * 2 ** retry);
        retry += 1;
        timer = window.setTimeout(connect, delay);
      };
      socket.onerror = () => socket?.close();
    };

    connect();
    return () => {
      intentional = true;
      if (timer) window.clearTimeout(timer);
      socket?.close();
    };
  }, [workspaceId]);

  return { connected, reconnecting };
}
