import { useState } from "react";
import { AppShell, type AppRoute } from "./components/AppShell";
import { CatalystHubPage } from "./pages/CatalystHubPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LedgerPage } from "./pages/LedgerPage";
import { StockDetailPage } from "./pages/StockDetailPage";
import { WatchlistPage } from "./pages/WatchlistPage";

export function App() {
  const [route, setRoute] = useState<AppRoute>("dashboard");
  const [selectedSymbol, setSelectedSymbol] = useState("600519");
  const [unreadAlerts, setUnreadAlerts] = useState(0);
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    document.documentElement.dataset.theme === "dark" ? "dark" : "light"
  );

  const handleNavigate = (nextRoute: AppRoute, symbol?: string) => {
    if (symbol) setSelectedSymbol(symbol);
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
      {route === "watchlist" && (
        <WatchlistPage onOpenStock={(sym) => handleNavigate("stock", sym)} />
      )}
      {route === "stock" && (
        <StockDetailPage
          symbol={selectedSymbol}
          theme={theme}
          onSwitchSymbol={(sym) => setSelectedSymbol(sym)}
        />
      )}
      {route === "catalysts" && (
        <CatalystHubPage onOpenStock={(sym) => handleNavigate("stock", sym)} />
      )}
      {route === "ledger" && (
        <LedgerPage onOpenStock={(sym) => handleNavigate("stock", sym)} />
      )}
    </AppShell>
  );
}

export default App;
