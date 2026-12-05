import { useEffect, useRef, useState } from "react";
import { AppShell, type AppRoute } from "./components/AppShell";
import { api } from "./lib/api";
import { CatalystHubPage } from "./pages/CatalystHubPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LedgerPage } from "./pages/LedgerPage";
import { MarketPage } from "./pages/MarketPage";
import { StockDetailPage } from "./pages/StockDetailPage";
import { StrategyStudioPage } from "./pages/StrategyStudioPage";
import { WatchlistPage } from "./pages/WatchlistPage";

export function App() {
  const [route, setRoute] = useState<AppRoute>("dashboard");
  const [selectedSymbol, setSelectedSymbol] = useState("");
  const userSelectedRef = useRef(false);
  const [selectedStrategyId, setSelectedStrategyId] = useState<number | null>(null);
  const [unreadAlerts, setUnreadAlerts] = useState(0);
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    document.documentElement.dataset.theme === "dark" ? "dark" : "light"
  );

  useEffect(() => {
    let active = true;
    Promise.allSettled([api.getLedgerSummary(), api.listWatchlist()]).then(([ledgerRes, watchRes]) => {
      if (!active || userSelectedRef.current) return;
      if (ledgerRes.status === "fulfilled") {
        const holdings = [
          ...(ledgerRes.value.tracks.A?.holdings ?? []),
          ...(ledgerRes.value.tracks.B?.holdings ?? []),
        ].sort((a, b) => b.cost_value - a.cost_value);
        if (holdings.length > 0) {
          setSelectedSymbol(holdings[0].symbol);
          return;
        }
      }
      if (watchRes.status === "fulfilled" && watchRes.value.length > 0) {
        setSelectedSymbol(watchRes.value[0].symbol);
      }
    });
    return () => {
      active = false;
    };
  }, []);

  const handleNavigate = (nextRoute: AppRoute, symbol?: string, strategyId?: number) => {
    if (symbol) {
      userSelectedRef.current = true;
      setSelectedSymbol(symbol);
    }
    if (strategyId !== undefined) setSelectedStrategyId(strategyId);
    setRoute(nextRoute);
  };

  return (
    <AppShell
      route={route}
      onNavigate={handleNavigate}
      unreadAlerts={unreadAlerts}
      selectedSymbol={selectedSymbol}
      onThemeChange={setTheme}
    >
      {route === "dashboard" && (
        <DashboardPage
          onOpenStock={(sym) => handleNavigate("stock", sym)}
          onOpenCatalysts={() => handleNavigate("catalysts")}
          onOpenLedger={() => handleNavigate("ledger")}
          onAlertsChanged={setUnreadAlerts}
        />
      )}
      {route === "market" && (
        <MarketPage theme={theme} onOpenStock={(sym) => handleNavigate("stock", sym)} />
      )}
      {route === "watchlist" && (
        <WatchlistPage onOpenStock={(sym) => handleNavigate("stock", sym)} />
      )}
      {route === "strategies" && (
        <StrategyStudioPage
          defaultSymbol={selectedSymbol}
          onApplyToStock={(sym, strategyId) => handleNavigate("stock", sym, strategyId)}
        />
      )}
      {route === "stock" && (
        <StockDetailPage
          symbol={selectedSymbol}
          theme={theme}
          initialStrategyId={selectedStrategyId}
          onSwitchSymbol={(sym) => {
            userSelectedRef.current = true;
            setSelectedSymbol(sym);
          }}
        />
      )}
      {route === "catalysts" && (
        <CatalystHubPage onOpenStock={(sym) => handleNavigate("stock", sym)} />
      )}
      {route === "ledger" && (
        <LedgerPage
          onOpenStock={(sym) => handleNavigate("stock", sym)}
          onOpenStrategyStudio={() => handleNavigate("strategies")}
        />
      )}
    </AppShell>
  );
}

export default App;
