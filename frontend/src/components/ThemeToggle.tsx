import { useEffect, useState } from "react";
import { Monitor, Moon, Sun } from "lucide-react";

type SchemePreference = "system" | "light" | "dark";

const STORAGE_KEY = "ashare-color-scheme";

function getSystemScheme(): "light" | "dark" {
  if (typeof window === "undefined" || !window.matchMedia) return "light";
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function readStoredPreference(): SchemePreference {
  try {
    const val = localStorage.getItem(STORAGE_KEY);
    if (val === "light" || val === "dark") return val;
  } catch {
    // ignore storage restriction
  }
  return "system";
}

function applyScheme(pref: SchemePreference) {
  const resolved = pref === "system" ? getSystemScheme() : pref;
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) {
    meta.setAttribute("content", pref === "system" ? "light dark" : pref);
  }
  document.documentElement.dataset.theme = resolved;
}

export function ThemeToggle({ onChange }: { onChange?: (resolved: "light" | "dark") => void }) {
  const [pref, setPref] = useState<SchemePreference>(() => readStoredPreference());

  useEffect(() => {
    applyScheme(pref);
    onChange?.(pref === "system" ? getSystemScheme() : pref);
  }, [pref, onChange]);

  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const handleMedia = () => {
      if (readStoredPreference() === "system") {
        applyScheme("system");
        onChange?.(getSystemScheme());
      }
    };
    const handleStorage = (e: StorageEvent) => {
      if (e.key === STORAGE_KEY) {
        const next = readStoredPreference();
        setPref(next);
      }
    };
    mq.addEventListener("change", handleMedia);
    window.addEventListener("storage", handleStorage);
    return () => {
      mq.removeEventListener("change", handleMedia);
      window.removeEventListener("storage", handleStorage);
    };
  }, [onChange]);

  const cycle = () => {
    const currentRendered = pref === "system" ? getSystemScheme() : pref;
    const target = currentRendered === "light" ? "dark" : "light";
    const systemNow = getSystemScheme();
    let next: SchemePreference;
    if (target === systemNow && pref !== "system") {
      next = "system";
      try {
        localStorage.removeItem(STORAGE_KEY);
      } catch {
        // ignore
      }
    } else {
      next = target;
      try {
        localStorage.setItem(STORAGE_KEY, target);
      } catch {
        // ignore
      }
    }
    setPref(next);
  };

  const resolved = pref === "system" ? getSystemScheme() : pref;
  return (
    <button
      type="button"
      onClick={cycle}
      className="v-btn v-btn--neutral"
      title={`主题模式: ${pref === "system" ? `跟随系统 (${resolved === "dark" ? "暗色" : "亮色"})` : pref === "dark" ? "暗色" : "亮色"}`}
      aria-label="切换明暗主题"
    >
      {pref === "system" ? (
        <Monitor size={15} />
      ) : resolved === "dark" ? (
        <Moon size={15} />
      ) : (
        <Sun size={15} />
      )}
      <span className="hidden sm:inline text-xs">
        {pref === "system" ? "自动" : resolved === "dark" ? "暗色" : "亮色"}
      </span>
    </button>
  );
}
