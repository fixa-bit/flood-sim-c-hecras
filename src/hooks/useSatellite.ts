import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { SatelliteReport } from "../lib/api";

/** Real satellite pictures for one published result, cached by result id. */
export function useSatellite(resultId: string | undefined) {
  const [cache, setCache] = useState<Record<string, SatelliteReport>>({});
  const known = resultId ? cache[resultId] : undefined;
  useEffect(() => {
    if (!resultId || known) return;
    const controller = new AbortController();
    void api<SatelliteReport>(
      `results/${encodeURIComponent(resultId)}/satellite`,
      undefined,
      { signal: controller.signal },
    )
      .catch((error: Error) => ({ available: false, reason: error.message, scenes: [] }))
      .then((report) => {
        if (!controller.signal.aborted)
          setCache((current) => ({ ...current, [resultId]: report }));
      });
    return () => controller.abort();
  }, [resultId, known]);
  return known;
}
