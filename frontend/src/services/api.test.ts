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

  it("explains which field a validation error is about", async () => {
    mockFetch(422, { detail: [{ type: "greater_than", loc: ["body", "quantity"], msg: "Input should be greater than 0" }] });
    await expect(api.createOrder({})).rejects.toMatchObject({ status: 422, message: "quantity: Input should be greater than 0" });
  });

  it("says the backend is down instead of showing a JSON parse error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>Bad gateway</html>", { status: 502 })));
    await expect(api.health()).rejects.toMatchObject({ status: 502, message: expect.stringContaining("not responding") });
  });

  it("cancels a resting order", async () => {
    const fetchMock = mockFetch(200, { order: { id: 5, status: "CANCELLED" } });
    await api.cancelOrder(5);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/orders/5/cancel");
    expect(fetchMock.mock.calls[0][1].method).toBe("POST");
  });
});
