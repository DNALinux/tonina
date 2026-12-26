import { useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  FileImage,
  ListChecks,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  PlayCircle,
  Settings,
  Wrench,
} from "lucide-react";
import { api } from "../lib/api";
import type { User } from "../lib/types";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { FileExplorer } from "./FileExplorer";
import { ConversationMenu } from "./ConversationMenu";
import { ThemeToggle } from "./ThemeToggle";
import { WorkspaceSelector } from "./WorkspaceSelector";
import { Button } from "./ui/Button";

function HeaderLink({
  to,
  label,
  icon: Icon,
  active,
}: {
  to: string;
  label: string;
  icon: typeof Wrench;
  active: boolean;
}) {
  return (
    <Link
      to={to}
      className={`inline-flex h-9 items-center gap-1.5 rounded-md px-2 text-xs ${
        active
          ? "bg-slate-100 text-slate-900 dark:bg-slate-800 dark:text-slate-100"
          : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100"
      }`}
    >
      <Icon className="h-3.5 w-3.5" />
      <span className="hidden lg:inline">{label}</span>
    </Link>
  );
}

export function AppShell({ user }: { user: User }) {
  const location = useLocation();
  const queryClient = useQueryClient();
  const { current } = useCurrentWorkspace();
  const [sidebarWidth, setSidebarWidth] = useState(300);
  const [collapsed, setCollapsed] = useState(false);

  const isWorkspace =
    location.pathname === "/" || location.pathname === "/overview";

  function startResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = sidebarWidth;
    const move = (moveEvent: PointerEvent) => {
      setSidebarWidth(Math.min(520, Math.max(220, startWidth + moveEvent.clientX - startX)));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  async function handleLogout() {
    await api.logout().catch(() => undefined);
    queryClient.clear();
    window.location.assign("/");
  }

  return (
    <div className="flex h-screen flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-slate-200 bg-white px-3 dark:border-slate-800 dark:bg-slate-900">
        <Link to="/" className="flex items-center gap-2" aria-label="DNALinux home">
          <img
            src="/dnalinux-logo.png"
            alt=""
            className="h-7 w-7 object-contain"
          />
          <span className="text-sm font-semibold tracking-tight">DNALinux</span>
        </Link>

        {isWorkspace ? (
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setCollapsed((value) => !value)}
            aria-label={collapsed ? "Show file explorer" : "Hide file explorer"}
            title={collapsed ? "Show file explorer" : "Hide file explorer"}
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" />
            ) : (
              <PanelLeftClose className="h-4 w-4" />
            )}
          </Button>
        ) : null}

        <div className="mx-2 h-5 w-px bg-slate-200 dark:bg-slate-800" />
        <WorkspaceSelector />

        {location.pathname === "/" && current ? (
          <>
            <div className="mx-2 hidden h-5 w-px bg-slate-200 sm:block dark:bg-slate-800" />
            <div className="hidden sm:block">
              <ConversationMenu workspaceId={current.id} />
            </div>
          </>
        ) : null}

        <nav className="ml-2 hidden items-center gap-0.5 md:flex">
          <HeaderLink
            to="/tools"
            label="Tools"
            icon={Wrench}
            active={location.pathname.startsWith("/tools")}
          />
          <HeaderLink
            to="/plans"
            label="Plans"
            icon={ListChecks}
            active={location.pathname.startsWith("/plans")}
          />
          <HeaderLink
            to="/runs"
            label="Runs"
            icon={PlayCircle}
            active={location.pathname.startsWith("/runs")}
          />
          <HeaderLink
            to="/figures"
            label="Figures"
            icon={FileImage}
            active={location.pathname.startsWith("/figures")}
          />
        </nav>

        <div className="ml-auto flex items-center gap-1.5">
          <Link
            to="/settings"
            className="inline-flex h-9 items-center gap-2 rounded-md px-2.5 text-sm text-slate-700 hover:bg-slate-200 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            <Settings className="h-4 w-4" />
            <span className="hidden sm:inline">Settings</span>
          </Link>
          <ThemeToggle />
          <div className="mx-1 h-5 w-px bg-slate-200 dark:bg-slate-800" />
          <span className="hidden text-xs text-slate-500 sm:inline dark:text-slate-400">
            {user.username}
          </span>
          <Button
            variant="ghost"
            size="icon"
            onClick={handleLogout}
            aria-label="Sign out"
            title="Sign out"
          >
            <LogOut className="h-4 w-4" />
          </Button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        {isWorkspace && current && !collapsed ? (
          <>
            <aside
              className="min-h-0 shrink-0 overflow-hidden border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
              style={{ width: sidebarWidth }}
            >
              <FileExplorer workspaceId={current.id} />
            </aside>
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="Resize file explorer"
              onPointerDown={startResize}
              className="w-1 cursor-col-resize bg-transparent hover:bg-emerald-500/30"
            />
          </>
        ) : null}

        <main className="min-h-0 min-w-0 flex-1 overflow-auto">
          <Outlet />
        </main>
      </div>

      <footer className="flex h-7 shrink-0 items-center justify-between border-t border-slate-200 bg-white px-3 text-[10px] text-slate-400 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-500">
        <span>Phase 3 · execution</span>
        <span>Plans, rootless Podman runs, validation and provenance</span>
      </footer>
    </div>
  );
}
