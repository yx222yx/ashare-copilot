import { useState, type FormEvent, type ReactNode } from "react";
import {
  Activity,
  BarChart3,
  BookOpenCheck,
  CandlestickChart,
  Compass,
  Globe2,
  Layers,
  Search,
} from "lucide-react";
import { ThemeToggle } from "./ThemeToggle";

export type AppRoute =
  | "dashboard"
  | "market"
  | "watchlist"
  | "strategies"
  | "stock"
  | "catalysts"
  | "ledger";

interface AppShellProps {
  route: AppRoute;
  onNavigate: (route: AppRoute, symbol?: string, strategyId?: number) => void;
  unreadAlerts: number;
  selectedSymbol: string;
  onThemeChange: (resolved: "light" | "dark") => void;
  children: ReactNode;
}

const NAV_ITEMS: Array<{ id: AppRoute; label: string; shortLabel: string; icon: typeof Activity }> = [
  { id: "dashboard", label: "驾驶舱", shortLabel: "驾驶舱", icon: Activity },
  { id: "market", label: "大盘板块", shortLabel: "大盘", icon: BarChart3 },
  { id: "watchlist", label: "标的池", shortLabel: "标的池", icon: Layers },
  { id: "strategies", label: "策略工坊", shortLabel: "策略", icon: Compass },
  { id: "stock", label: "个股计划", shortLabel: "个股", icon: CandlestickChart },
  { id: "catalysts", label: "全球催化", shortLabel: "催化", icon: Globe2 },
  { id: "ledger", label: "账本复盘", shortLabel: "账本", icon: BookOpenCheck },
];

export function AppShell({
  route,
  onNavigate,
  unreadAlerts,
  selectedSymbol,
  onThemeChange,
  children,
}: AppShellProps) {
  const [symbolQuery, setSymbolQuery] = useState("");

  const handleSearch = (e: FormEvent) => {
    e.preventDefault();
    const cleaned = symbolQuery.trim();
    if (/^(?:[03468][0-9]{5}|92[0-9]{4})$/.test(cleaned)) {
      onNavigate("stock", cleaned);
      setSymbolQuery("");
    }
  };

  return (
    <div className="min-h-screen flex flex-col overflow-x-clip">
      <header
        className="sticky top-0 z-30 backdrop-blur-md"
        style={{
          backgroundColor: "color-mix(in srgb, var(--v-paper) 88%, transparent)",
          borderBottom: "1px solid var(--v-rule)",
        }}
      >
        <div className="max-w-7xl mx-auto px-3 sm:px-6 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => onNavigate("dashboard")}
              className="flex items-baseline gap-2 bg-transparent border-0 p-0 cursor-pointer text-left"
            >
              <span className="v-wordmark text-xl">AShare Copilot</span>
              <span className="v-kicker hidden md:inline">Dual-Track Guardrails</span>
            </button>
          </div>

          <nav aria-label="主导航" className="hidden lg:flex items-center gap-1">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = route === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onNavigate(item.id)}
                  aria-current={active ? "page" : undefined}
                  className={`v-btn ${active ? "v-btn--tonal" : "v-btn--neutral"}`}
                  style={{
                    backgroundColor: active ? "var(--v-accent-soft)" : "transparent",
                    boxShadow: "none",
                    padding: "7px 11px",
                    fontSize: "13px",
                  }}
                >
                  <Icon size={15} />
                  <span>{item.label}</span>
                  {item.id === "dashboard" && unreadAlerts > 0 && (
                    <span
                      className="v-pill v-mono"
                      style={{
                        padding: "1px 6px",
                        fontSize: "11px",
                        backgroundColor: "var(--v-orange-soft)",
                        color: "var(--v-orange-text)",
                      }}
                    >
                      {unreadAlerts}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            <form onSubmit={handleSearch} className="flex items-center gap-1.5">
              <div className="relative">
                <input
                  type="text"
                  value={symbolQuery}
                  onChange={(e) => setSymbolQuery(e.target.value)}
                  placeholder={selectedSymbol ? `6位代码（当前 ${selectedSymbol}）` : "输入6位A股代码"}
                  aria-label="输入6位A股代码直达个股"
                  className="v-input v-mono w-[138px] sm:w-[172px]"
                  style={{ padding: "6px 10px 6px 28px", fontSize: "12.5px" }}
                />
                <Search
                  size={13}
                  style={{
                    position: "absolute",
                    left: "9px",
                    top: "50%",
                    transform: "translateY(-50%)",
                    color: "var(--v-ink-3)",
                  }}
                />
              </div>
              <button type="submit" className="v-btn v-btn--tonal" style={{ padding: "6px 10px" }}>
                直达
              </button>
            </form>
            <ThemeToggle onChange={onThemeChange} />
          </div>
        </div>

        {/* Mobile & Tablet Nav Bar (verified at 390px) */}
        <nav
          aria-label="移动端主导航"
          className="lg:hidden flex items-center gap-1.5 px-3 pb-2 overflow-x-auto"
          style={{ scrollbarWidth: "thin" }}
        >
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = route === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onNavigate(item.id)}
                aria-current={active ? "page" : undefined}
                className={`v-btn ${active ? "v-btn--tonal" : "v-btn--neutral"} shrink-0`}
                style={{ padding: "5px 10px", fontSize: "12px" }}
              >
                <Icon size={13} />
                <span>{item.shortLabel}</span>
                {item.id === "dashboard" && unreadAlerts > 0 && (
                  <span
                    className="v-mono text-[10px] px-1 rounded"
                    style={{ backgroundColor: "var(--v-orange-soft)", color: "var(--v-orange-text)" }}
                  >
                    {unreadAlerts}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="flex-1 max-w-7xl w-full mx-auto px-3 sm:px-6 py-5 v-fade-enter">
        {children}
      </main>
    </div>
  );
}
