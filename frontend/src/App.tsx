import { useEffect } from "react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { RefreshCw } from "lucide-react";
import { ApiError, api } from "./lib/api";
import type { User } from "./lib/types";
import { useThemeStore } from "./store/theme";
import { LoginPage } from "./components/LoginPage";
import { AppShell } from "./components/AppShell";
import { WorkspacePage } from "./pages/WorkspacePage";
import { ChatPage } from "./pages/ChatPage";
import { ToolsPage } from "./pages/ToolsPage";
import { PlansPage } from "./pages/PlansPage";
import { RunsPage } from "./pages/RunsPage";
import { FiguresPage } from "./pages/FiguresPage";
import { SettingsPage } from "./pages/SettingsPage";
import { Button } from "./components/ui/Button";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false },
  },
});

function ThemeEffect() {
  const theme = useThemeStore((state) => state.theme);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);
  return null;
}

function Splash() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 text-slate-200">
      <div className="flex items-center gap-3">
        <img
          src="/dnalinux-logo.png"
          alt=""
          className="h-9 w-9 animate-pulse object-contain"
        />
        <span className="text-sm">Loading DNALinux…</span>
      </div>
    </div>
  );
}

function FatalError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-100 px-4 dark:bg-slate-950">
      <div className="max-w-md rounded-lg border border-slate-200 bg-white p-6 text-center shadow dark:border-slate-800 dark:bg-slate-900">
        <h1 className="mb-2 text-lg font-semibold text-slate-900 dark:text-slate-100">
          Cannot reach DNALinux
        </h1>
        <p className="mb-4 text-sm text-slate-600 dark:text-slate-400">{message}</p>
        <Button onClick={onRetry}>
          <RefreshCw className="h-4 w-4" /> Retry
        </Button>
      </div>
    </div>
  );
}

function AuthenticatedApp({ user }: { user: User }) {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell user={user} />}>
          <Route path="/" element={<ChatPage />} />
          <Route path="/overview" element={<WorkspacePage />} />
          <Route path="/tools" element={<ToolsPage />} />
          <Route path="/plans" element={<PlansPage />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/figures" element={<FiguresPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}

function Root() {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });

  useEffect(() => {
    api.csrf().catch(() => undefined);
  }, []);

  if (me.isPending) return <Splash />;

  if (me.isError) {
    const error = me.error;
    if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
      return (
        <LoginPage
          onSuccess={(data) => {
            queryClient.setQueryData(["me"], data);
          }}
        />
      );
    }
    return <FatalError message={error.message} onRetry={() => me.refetch()} />;
  }

  return <AuthenticatedApp user={me.data.user} />;
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeEffect />
      <Root />
    </QueryClientProvider>
  );
}
