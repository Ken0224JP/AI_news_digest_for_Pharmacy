async function hashEndpoint(endpoint) {
  const data = new TextEncoder().encode(endpoint);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export async function onRequestPost({ request, env }) {
  try {
    const sub = await request.json();
    if (!sub || !sub.endpoint || !sub.keys || !sub.keys.p256dh || !sub.keys.auth) {
      return Response.json({ error: "Invalid subscription object" }, { status: 400 });
    }
    const key = `sub:${await hashEndpoint(sub.endpoint)}`;
    await env.PUSH_SUBSCRIPTIONS.put(
      key,
      JSON.stringify({
        endpoint: sub.endpoint,
        expirationTime: sub.expirationTime ?? null,
        keys: {
          p256dh: sub.keys.p256dh,
          auth: sub.keys.auth,
        },
        updatedAt: new Date().toISOString(),
      })
    );
    return Response.json({ ok: true });
  } catch (_) {
    return Response.json({ error: "Invalid JSON" }, { status: 400 });
  }
}

export async function onRequestDelete({ request, env }) {
  try {
    const body = await request.json();
    if (!body || !body.endpoint) {
      return Response.json({ error: "Missing endpoint" }, { status: 400 });
    }
    const key = `sub:${await hashEndpoint(body.endpoint)}`;
    await env.PUSH_SUBSCRIPTIONS.delete(key);
    return Response.json({ ok: true });
  } catch (_) {
    return Response.json({ error: "Invalid JSON" }, { status: 400 });
  }
}
