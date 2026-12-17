import { useState, useMemo, useCallback } from "react";

const ACCESS_TOKEN_STORAGE_KEY = "onemix_access_token";

function readStoredAccessToken(): string {
  try {
    return window.localStorage.getItem(ACCESS_TOKEN_STORAGE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function useApiKeys() {
  const [accessToken, setAccessTokenState] = useState<string>(readStoredAccessToken);
  const [apiKey, setApiKey] = useState("");
  const [arkKey, setArkKey] = useState("");
  const [gptImageKey, setGptImageKey] = useState("");

  const setAccessToken = useCallback((value: string) => {
    const trimmed = value.trim();
    setAccessTokenState(trimmed);
    try {
      if (trimmed) {
        window.localStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, trimmed);
      } else {
        window.localStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
      }
    } catch {
      // 忽略隐私模式等 localStorage 写入失败
    }
  }, []);

  const headers = useMemo(() => {
    const h: Record<string, string> = {};
    if (accessToken.trim()) h["X-OneMix-Token"] = accessToken.trim();
    if (apiKey.trim()) h["X-DashScope-Key"] = apiKey.trim();
    if (arkKey.trim()) h["X-Ark-Key"] = arkKey.trim();
    if (gptImageKey.trim()) h["X-OpenAI-Key"] = gptImageKey.trim();
    return h;
  }, [accessToken, apiKey, arkKey, gptImageKey]);

  return {
    accessToken,
    setAccessToken,
    apiKey,
    setApiKey,
    arkKey,
    setArkKey,
    gptImageKey,
    setGptImageKey,
    headers,
  };
}
