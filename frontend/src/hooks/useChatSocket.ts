import { useCallback, useEffect, useRef, useState } from "react";

export type ChatSocketEvent = { type: string } & Record<string, unknown>;

export function useChatSocket(
  conversationId: string | null,
  onEvent: (event: ChatSocketEvent) => void,
) {
  const [connected, setConnected] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const socketRef = useRef<WebSocket | null>(null);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    if (!conversationId) {
      setConnected(false);
      setReconnecting(false);
      return;
    }

    let intentionalClose = false;
    let retry = 0;
    let timer: number | undefined;
    let socket: WebSocket | null = null;

    const connect = () => {
      const protocol = window.location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(
        `${protocol}://${window.location.host}/ws/chat/${conversationId}/`,
      );
      socketRef.current = socket;

      socket.onopen = () => {
        retry = 0;
        setConnected(true);
        setReconnecting(false);
        onEventRef.current({ type: "socket.connected" });
      };
      socket.onmessage = (event) => {
        try {
          onEventRef.current(JSON.parse(event.data) as ChatSocketEvent);
        } catch {
          /* ignore malformed frames */
        }
      };
      socket.onclose = (event) => {
        setConnected(false);
        if (intentionalClose) return;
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
      socket.onerror = () => {
        socket?.close();
      };
    };

    connect();

    return () => {
      intentionalClose = true;
      if (timer) window.clearTimeout(timer);
      socket?.close();
      socketRef.current = null;
    };
  }, [conversationId]);

  const send = useCallback((payload: unknown): boolean => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify(payload));
    return true;
  }, []);

  return { connected, reconnecting, send };
}
