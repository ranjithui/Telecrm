"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type ApiError } from "./api";

/** Loads JSON from the API whenever `path` changes. Pass null to skip. */
export function useLoad<T>(path: string | null) {
  const [state, setState] = useState<{ data: T | null; error: string }>({ data: null, error: "" });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!path) return;
    let alive = true;
    api<T>(path).then(
      (data) => alive && setState({ data, error: "" }),
      (e: ApiError) => alive && setState((s) => ({ ...s, error: e.message })),
    );
    return () => {
      alive = false;
    };
  }, [path, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const setData = useCallback((data: T) => setState({ data, error: "" }), []);
  return { data: state.data, error: state.error, reload, setData };
}
