import { buildPushPayload } from "@block65/webcrypto-web-push";

export async function onRequestPost({ request, env }) {
  const authHeader = request.headers.get("Authorization") || "";
  const expected = `Bearer ${env.NOTIFY_API_TOKEN || ""}`;
  if (!env.NOTIFY_API_TOKEN || authHeader !== expected) {
    return Response.json({ error: "Unauthorized" }, { status: 401 });
  }

  let body = {};
  try {
    body = await request.json();
  } catch (_) {
    return Response.json({ error: "Invalid JSON" }, { status: 400 });
  }

  const payloadData = {
    title: body.title || "AIニュースダイジェスト 更新",
    body: body.body || "本日の最新号が公開されました。",
    url: body.url || "/",
  };

  const vapid = {
    subject: env.VAPID_SUBJECT,
    publicKey: env.VAPID_PUBLIC_KEY,
    privateKey: env.VAPID_PRIVATE_KEY,
  };

  const list = await env.PUSH_SUBSCRIPTIONS.list({ prefix: "sub:" });
  let sent = 0;
  let removed = 0;
  let failed = 0;

  await Promise.all(
    list.keys.map(async ({ name }) => {
      const raw = await env.PUSH_SUBSCRIPTIONS.get(name);
      if (!raw) return;
      try {
        const sub = JSON.parse(raw);
        const reqInit = await buildPushPayload(
          {
            data: JSON.stringify(payloadData),
            options: { ttl: 86400 },
          },
          sub,
          vapid
        );
        const res = await fetch(sub.endpoint, reqInit);
        if (res.ok) {
          sent += 1;
        } else if (res.status === 404 || res.status === 410) {
          await env.PUSH_SUBSCRIPTIONS.delete(name);
          removed += 1;
        } else {
          failed += 1;
        }
      } catch (_) {
        failed += 1;
      }
    })
  );

  return Response.json({
    ok: true,
    total: list.keys.length,
    sent,
    removed,
    failed,
  });
}
