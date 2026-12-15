import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "./api";

function mockFetch(status: number, body: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(body === null ? "" : JSON.stringify(body), { status }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api client", () => {
  it("posts orders as JSON to the versioned API", async () => {
    const fetchMock = mockFetch(200, { order: { id: 7 }, simulated: true });

    const result = await api.createOrder({ symbol: "AAPL", side: "BUY", quantity: 1 });

    expect(result).toEqual({ order: { id: 7 }, simulated: true });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/orders");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ symbol: "AAPL", side: "BUY", quantity: 1 });
  });

  it("surfaces a Judge rejection message and keeps its details", async () => {
    const detail = {
      message: "Master Trade Judge did not approve this order.",
      decision: "REJECTED",
      reasons: ["Stop-loss must be below the entry price for a long position."],
    };
    mockFetch(409, { detail });

    const error = await api.createOrder({ symbol: "AAPL" }).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect((error as ApiError).message).toBe("Master Trade Judge did not approve this order.");
    expect((error as ApiError).detail).toEqual(detail);
  });

  it("uses a plain string detail as the message", async () => {
    mockFetch(503, { detail: "DEMO data cannot be used for simulated fills." });

    await expect(api.get("/positions")).rejects.toMatchObject({
      status: 503,
      message: "DEMO data cannot be used for simulated fills.",
    });
  });
});
