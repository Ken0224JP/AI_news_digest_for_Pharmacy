(function () {
  "use strict";

  function urlBase64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const rawData = window.atob(base64);
    const outputArray = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; i += 1) {
      outputArray[i] = rawData.charCodeAt(i);
    }
    return outputArray;
  }

  function initDigestUpdateBanner() {
    const buildMeta = document.querySelector('meta[name="digest-build-id"]');
    const banner = document.getElementById("update-banner");
    const reloadBtn = document.getElementById("update-reload-btn");
    const dismissBtn = document.getElementById("update-dismiss-btn");
    if (!buildMeta || !banner) return;

    const currentBuildId = buildMeta.getAttribute("content");
    let lastCheckedAt = Date.now();
    const CHECK_INTERVAL_MS = 30 * 1000;

    function showBanner() {
      banner.hidden = false;
    }

    if (reloadBtn) {
      reloadBtn.addEventListener("click", function () {
        window.location.reload();
      });
    }
    if (dismissBtn) {
      dismissBtn.addEventListener("click", function () {
        banner.hidden = true;
      });
    }

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.addEventListener("message", function (event) {
        if (event.data && event.data.type === "DIGEST_UPDATED") {
          showBanner();
        }
      });
    }

    async function checkForUpdate() {
      const now = Date.now();
      if (now - lastCheckedAt < CHECK_INTERVAL_MS) return;
      lastCheckedAt = now;
      try {
        const res = await fetch("/version.json", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        if (data.build_id && data.build_id !== currentBuildId) {
          showBanner();
        }
      } catch (_) {
        // オフライン時などは無視
      }
    }

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") {
        checkForUpdate();
      }
    });
  }

   document.addEventListener("DOMContentLoaded", async function () {
    initDigestUpdateBanner();
    const toggle = document.getElementById("notify-toggle");
    const statusText = document.getElementById("notify-status-text");
    if (!toggle || !statusText) return;

    function setUI(checked, disabled, message) {
      toggle.checked = checked;
      toggle.disabled = disabled;
      statusText.textContent = message;
    }

    const supported =
      "serviceWorker" in navigator &&
      "PushManager" in window &&
      "Notification" in window;

    if (!supported) {
      setUI(false, true, "このブラウザは通知非対応です");
      return;
    }

    if (Notification.permission === "denied") {
      setUI(false, true, "ブラウザ設定で通知がブロックされています");
      return;
    }

    let registration;
    try {
      registration = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
      const existing = await registration.pushManager.getSubscription();
      if (existing) {
        setUI(true, false, "更新通知オン");
      } else {
        setUI(false, false, "更新通知オフ");
      }
    } catch (_) {
      setUI(false, true, "通知機能の初期化に失敗しました");
      return;
    }

    toggle.addEventListener("change", async function () {
      const wantEnable = toggle.checked;
      toggle.disabled = true;

      if (wantEnable) {
        statusText.textContent = "登録中...";
        try {
          const permission = await Notification.requestPermission();
          if (permission !== "granted") {
            setUI(false, permission === "denied", permission === "denied" ? "通知がブロックされています" : "通知が許可されませんでした");
            return;
          }

          const keyRes = await fetch("/api/vapid-public-key", { cache: "no-store" });
          if (!keyRes.ok) throw new Error("Failed to fetch VAPID key");
          const { publicKey } = await keyRes.json();

          const subscription = await registration.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: urlBase64ToUint8Array(publicKey),
          });

          const saveRes = await fetch("/api/subscribe", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(subscription),
          });
          if (!saveRes.ok) throw new Error("Failed to save subscription");

          setUI(true, false, "更新通知オン");
        } catch (_) {
          setUI(false, false, "通知の登録に失敗しました");
        }
      } else {
        statusText.textContent = "解除中...";
        try {
          const current = await registration.pushManager.getSubscription();
          if (current) {
            await fetch("/api/subscribe", {
              method: "DELETE",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ endpoint: current.endpoint }),
            });
            await current.unsubscribe();
          }
          setUI(false, false, "更新通知オフ");
        } catch (_) {
          setUI(true, false, "通知の解除に失敗しました");
        }
      }
    });
  });
})();
