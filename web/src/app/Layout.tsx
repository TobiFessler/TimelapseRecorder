import { cn } from "cn";
import { Activity, Camera, Film, Settings } from "lucide-react";
import { NavLink, Outlet } from "react-router";
import { Toaster } from "@/components/ui/sonner";
import { useConnection } from "@/shared/api/events";

const TABS = [
  { to: "/", label: "Status", Icon: Activity },
  { to: "/szenen", label: "Szenen", Icon: Film },
  { to: "/recorder", label: "Recorder", Icon: Camera },
  { to: "/system", label: "System", Icon: Settings },
];

export function Layout() {
  return (
    <div className="mx-auto min-h-dvh max-w-xl pb-[calc(4rem+env(safe-area-inset-bottom))]">
      <header className="flex items-center justify-between px-4 pt-4 pb-2">
        <h1 className="font-heading text-xl">Zeitmaschine</h1>
        <ConnectionIndicator />
      </header>
      <main className="px-4 pb-4">
        <Outlet />
      </main>
      <nav className="fixed inset-x-0 bottom-0 border-t bg-background pb-[env(safe-area-inset-bottom)]">
        <div className="mx-auto grid max-w-xl grid-cols-4">
          {TABS.map(({ to, label, Icon }) => (
            <NavLink
              key={to}
              to={to}
              // Szenen stays marked on a scene's page.
              end={to === "/"}
              className={({ isActive }) =>
                cn(
                  "flex h-16 flex-col items-center justify-center gap-1 text-xs",
                  isActive ? "text-primary" : "text-muted-foreground",
                )
              }
            >
              <Icon className="size-5" aria-hidden />
              {label}
            </NavLink>
          ))}
        </div>
      </nav>
      {/* At the top: the tab bar covers the bottom. */}
      <Toaster position="top-center" />
    </div>
  );
}

function ConnectionIndicator() {
  const connected = useConnection() === "connected";
  return (
    <span
      role="status"
      className="flex items-center gap-2 text-xs text-muted-foreground"
    >
      <span
        aria-hidden
        className={cn(
          "size-2 rounded-full",
          connected ? "bg-ok" : "animate-pulse bg-primary",
        )}
      />
      {connected ? "Verbunden" : "Verbinde …"}
    </span>
  );
}
