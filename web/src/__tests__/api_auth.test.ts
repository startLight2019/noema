import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiFetch,
  clearAuthTokens,
  getAccessToken,
  getRefreshToken,
  setActiveUserRole,
  setAuthToken,
  setAuthTokens,
} from "../api";

function makeMemoryStorage() {
  const store = new Map<string, string>();
  return {
    getItem: (key: string) => (store.has(key) ? store.get(key)! : null),
    setItem: (key: string, val: string) => {
      store.set(key, String(val));
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => store.clear(),
  };
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("apiFetch auth headers & JWT refresh", () => {
  let dispatchSpy: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    vi.stubGlobal("sessionStorage", makeMemoryStorage());
    dispatchSpy = vi.fn();
    vi.stubGlobal("window", { dispatchEvent: dispatchSpy });
    clearAuthTokens();
    setActiveUserRole("ADMIN");
  });

  afterEach(() => {
    clearAuthTokens();
    vi.unstubAllGlobals();
  });

  it("injects x-user-role in dev mode and prioritizes explicit embed token over sessionStorage", async () => {
    const seenHeaders: Array<Record<string, string>> = [];
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      seenHeaders.push((init?.headers as Record<string, string>) || {});
      return jsonResponse(200, { ok: true });
    });
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch("/api/v1/domain/metrics");
    expect(seenHeaders[0]["x-user-role"]).toBe("ADMIN");
    expect(seenHeaders[0].Authorization).toBeUndefined();

    setActiveUserRole("REGIONAL_ANALYST");
    await apiFetch("/api/v1/domain/metrics");
    expect(seenHeaders[1]["x-user-role"]).toBe("REGIONAL_ANALYST");

    setAuthTokens("access-user-1", "refresh-user-1");
    await apiFetch("/api/v1/domain/metrics");
    expect(seenHeaders[2].Authorization).toBe("Bearer access-user-1");

    setAuthToken("embed-token-xyz");
    await apiFetch("/api/v1/domain/metrics");
    expect(seenHeaders[3].Authorization).toBe("Bearer embed-token-xyz");
  });

  it("refreshes expired JWT on 401/403 and retries once with fresh token", async () => {
    setAuthTokens("expired-access", "valid-refresh");
    const authCalls: string[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      const hdrs = (init?.headers as Record<string, string>) || {};
      if (url === "/api/v1/auth/refresh") {
        expect(JSON.parse(String(init?.body))).toEqual({ refresh_token: "valid-refresh" });
        return jsonResponse(200, { access_token: "fresh-access-2", token_type: "bearer" });
      }
      authCalls.push(hdrs.Authorization || "");
      if (authCalls.length === 1) {
        return jsonResponse(403, { detail: "Bearer Token 已过期，请重新登录。" });
      }
      return jsonResponse(200, { rows: [1, 2] });
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await apiFetch("/api/v1/sessions");
    expect(res.status).toBe(200);
    expect(authCalls).toEqual(["Bearer expired-access", "Bearer fresh-access-2"]);
    expect(getAccessToken()).toBe("fresh-access-2");
    expect(getRefreshToken()).toBe("valid-refresh");
    expect(dispatchSpy).not.toHaveBeenCalled();
  });

  it("does not refresh or log out on RBAC role denial", async () => {
    setAuthTokens("analyst-access", "analyst-refresh");
    const fetchMock = vi.fn(async () =>
      jsonResponse(403, { detail: "需要 ADMIN 管理员权限。" }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const res = await apiFetch("/api/v1/policies/roles");
    expect(res.status).toBe(403);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(getAccessToken()).toBe("analyst-access");
    expect(dispatchSpy).not.toHaveBeenCalled();
  });

  it("clears tokens and emits noema:auth-expired when refresh fails", async () => {
    setAuthTokens("bad-access", "expired-refresh");
    const fetchMock = vi.fn(async (url: string) => {
      if (url === "/api/v1/auth/refresh") {
        return jsonResponse(403, { detail: "Bearer Token 已过期，请重新登录。" });
      }
      return jsonResponse(401, { detail: "Unauthorized" });
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await apiFetch("/api/v1/sessions");
    expect(res.status).toBe(401);
    expect(getAccessToken()).toBe("");
    expect(getRefreshToken()).toBe("");
    expect(dispatchSpy).toHaveBeenCalledTimes(1);
    const ev = dispatchSpy.mock.calls[0][0] as CustomEvent;
    expect(ev.type).toBe("noema:auth-expired");
  });
});
