// STU Media Downloader — Background Service Worker

// ─────────────────────────────────────────────────────────────────────────────
// HLS Stream Interceptor  (M3U8 direct + .ts segment → auto-construct M3U8)
//
// Many streaming sites (vixeo.io, vidsonic.net, etc.) serve video via HLS.
// The browser video player (HLS.js / Shaka) fetches segments as .ts files.
// We intercept both:
//   • Direct .m3u8 playlist requests  → capture as-is
//   • .ts segment requests            → auto-construct the index-v1-a1.m3u8 URL
//     e.g. /path/seg-1-v1-a1.ts?expires=... → /path/index-v1-a1.m3u8?expires=...
// ─────────────────────────────────────────────────────────────────────────────

const streamsKey = (tabId) => `streams_tab_${tabId}`;

function isHlsSiteExcluded(pageUrl, rawList) {
  const entries = String(rawList || "").split(/[\n,\r]+/).map((s) => s.trim()).filter(Boolean);
  if (!entries.length) return false;
  let pageHost = "";
  try { pageHost = new URL(pageUrl).hostname.toLowerCase(); } catch (_) {}
  return entries.some((entry) => {
    try {
      const targetUrl = /^https?:\/\//i.test(entry) ? entry : `https://${entry}`;
      const targetHost = new URL(targetUrl).hostname.toLowerCase();
      return pageHost === targetHost || pageHost.endsWith(`.${targetHost}`) || pageUrl.toLowerCase().includes(entry.toLowerCase());
    } catch (_) {
      const needle = entry.toLowerCase();
      return pageHost === needle || pageHost.endsWith(`.${needle}`) || pageUrl.toLowerCase().includes(needle);
    }
  });
}

function hlsDetectionAllowed(settings, captured, pageUrl) {
  const pageHost = (() => { try { return new URL(pageUrl).hostname.toLowerCase(); } catch (_) { return ""; } })();
  const ruleDisabled = Array.isArray(settings?.site_rules) && settings.site_rules.some((rule) => {
    if (rule.hls_enabled !== false) return false;
    const match = String(rule.match || "").trim().toLowerCase();
    if (!match) return false;
    const target = match.replace(/^https?:\/\//, "").replace(/\/.*$/, "");
    return pageUrl.toLowerCase().includes(match) || pageHost === target || pageHost.endsWith(`.${target}`);
  });
  if (ruleDisabled) return false;
  const isDirect = /\.(mp4|webm|mkv|m4v)(\?|$)/i.test(captured.url);
  if (isDirect) return true;
  if (settings?.hls_detection_enabled === false) return false;
  return captured.type === "hls" || captured.type === "dash" || captured.type === "ts";
}

/**
 * Priority rank for captured stream URLs:
 * Priority 4 (Highest): Direct master.m3u8, video.m3u8, playlist.m3u8, index.m3u8, manifest.m3u8, .mpd (DASH)
 * Priority 3 (High):     Any other URL containing .m3u8
 * Priority 2 (Medium):   Direct video stream URLs (.mp4, .webm, .mkv, Facebook CDN video streams)
 * Priority 1 (Lowest):   Constructed M3U8 derived from .ts segment fallback or raw TS segment
 */
function getStreamPriority(url, streamObj) {
  if (!url) return 0;
  if (streamObj && streamObj.isConstructed) return 1;
  const lower = url.toLowerCase();
  if (
    lower.includes("master.m3u8") ||
    lower.includes("video.m3u8") ||
    lower.includes("playlist.m3u8") ||
    lower.includes("index.m3u8") ||
    lower.includes("manifest.m3u8") ||
    lower.includes(".mpd")
  ) {
    return 4;
  }
  if (lower.includes(".m3u8")) {
    return 3;
  }
  if (streamObj?.type === "video" || lower.includes("fbcdn.net") || lower.includes(".mp4")) {
    return 2;
  }
  return 1;
}

/**
 * Given a network request URL, detect if it's a media stream (HLS, DASH, Direct Video, or TS segment).
 * Returns { url, type, isConstructed, label } or null.
 */
function detectMediaStream(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  if (rawUrl.startsWith("blob:") || rawUrl.startsWith("data:")) return null;

  // Filter out non-media assets
  if (/\.(png|jpe?g|gif|webp|svg|ico|bmp|avif|css|js|json|html|xml|txt|woff2?|ttf|eot)(\?|$|#)/i.test(rawUrl)) {
    return null;
  }
  if (/google-analytics|doubleclick|googletagmanager|facebook\.com\/tr|pixel|clarity\.ms|telemetry/i.test(rawUrl)) {
    return null;
  }

  // 1. M3U8 HLS Playlist
  if (/\.m3u8(\?|$|#)/i.test(rawUrl) || /\/hls\//i.test(rawUrl)) {
    return { url: rawUrl, type: "hls", isConstructed: false, label: "HLS Stream (M3U8)" };
  }

  // 2. DASH Manifest (.mpd)
  if (/\.mpd(\?|$|#)/i.test(rawUrl) || /\/dash\//i.test(rawUrl)) {
    return { url: rawUrl, type: "dash", isConstructed: false, label: "DASH Stream (MPD)" };
  }

  // 3. TS segment — auto-construct master playlist URL
  if (/\.ts(\?|$|#)/i.test(rawUrl)) {
    const vixeoConstructed = rawUrl.replace(/seg-\d+-v\d+-a\d+\.ts/i, "index-v1-a1.m3u8");
    if (vixeoConstructed !== rawUrl) {
      return { url: vixeoConstructed, type: "hls", isConstructed: true, label: "HLS Stream (M3U8)" };
    }
    const generalConstructed = rawUrl.replace(/[^/?#]+\.ts(\?.*)?$/i, (match, query) => `index.m3u8${query || ""}`);
    if (generalConstructed !== rawUrl) {
      return { url: generalConstructed, type: "hls", isConstructed: true, label: "HLS Stream (M3U8)" };
    }
    return { url: rawUrl, type: "ts", isConstructed: false, label: "MPEG-TS Segment" };
  }

  // 4. Facebook Video CDN (fbcdn.net)
  if (/fbcdn\.net/i.test(rawUrl)) {
    if (/\.mp4(\?|$|#)/i.test(rawUrl) || /\/v\/t/i.test(rawUrl) || /bytestart=/i.test(rawUrl)) {
      try {
        const u = new URL(rawUrl);
        // Stripping bytestart/byteend allows full video download
        u.searchParams.delete("bytestart");
        u.searchParams.delete("byteend");
        return { url: u.toString(), type: "video", isConstructed: false, label: "Facebook Video (MP4)" };
      } catch (_) {
        return { url: rawUrl, type: "video", isConstructed: false, label: "Facebook Video (MP4)" };
      }
    }
  }

  // 5. Direct Video Streams (.mp4, .webm, .mkv, .m4v)
  if (/\.(mp4|webm|mkv|m4v)(\?|$|#)/i.test(rawUrl)) {
    let cleanUrl = rawUrl;
    try {
      const u = new URL(rawUrl);
      if (u.searchParams.has("bytestart")) {
        u.searchParams.delete("bytestart");
        u.searchParams.delete("byteend");
        cleanUrl = u.toString();
      }
    } catch (_) {}
    return { url: cleanUrl, type: "video", isConstructed: false, label: "Video Stream (MP4/WebM)" };
  }

  // 6. Generic Video playback stream (CDNs)
  if (/(videoplayback|video_stream|\/video\/)/i.test(rawUrl) && !/\.(jpg|png)/i.test(rawUrl)) {
    return { url: rawUrl, type: "video", isConstructed: false, label: "Video Stream" };
  }

  return null;
}

// ─────────────────────────────────────────────────────────────────────────────
// webRequest listener — observe .m3u8, .ts, .mpd, and video network requests
// ─────────────────────────────────────────────────────────────────────────────

chrome.webRequest.onBeforeRequest.addListener(
  (details) => {
    // Ignore background / extension-internal requests
    if (details.tabId < 0) return;

    const captured = detectMediaStream(details.url);
    if (!captured) return;

    const streamUrl = captured.url;
    const tabId     = details.tabId;

    chrome.tabs.get(tabId, (tab) => {
      if (chrome.runtime.lastError || !tab || !tab.url) return;
      if (tab.url.startsWith("chrome-extension://") || tab.url.startsWith("about:")) return;

      const pageUrl = tab.url;
      const key     = streamsKey(tabId);

      chrome.storage.local.get([key, "userSettings"], (result) => {
        if (chrome.runtime.lastError) return;
        const settings = result.userSettings || {};
        if (!hlsDetectionAllowed(settings, captured, pageUrl)) return;

        const streams = Array.isArray(result[key]) ? result[key] : [];

        // Deduplicate by URL
        if (streams.some((s) => s.url === streamUrl)) return;

        const entry = {
          url:           streamUrl,
          type:          captured.type,
          label:         captured.label,
          pageUrl:       pageUrl,
          pageTitle:     tab.title || pageUrl,
          timestamp:     Date.now(),
          priority:      getStreamPriority(streamUrl, captured),
          isConstructed: captured.isConstructed,
        };

        // Sort by Priority first (4 > 3 > 2 > 1), then newest timestamp
        const updated = [entry, ...streams]
          .sort((a, b) => (b.priority - a.priority) || (b.timestamp - a.timestamp))
          .slice(0, 10);

        const topStream = updated[0];

        // Persist per-tab list and highest-priority stream
        chrome.storage.local.set({
          [key]:         updated,
          detectedM3u8:  topStream.url,
          pageUrl:       topStream.pageUrl,
        });

        // Show "HLS" or "VID" badge so the user knows a stream was captured
        const badgeLabel = topStream.type === "hls" ? "HLS" : (topStream.type === "dash" ? "DASH" : "VID");
        updateBadge(tabId, updated.length, badgeLabel);
      });
    });
  },
  { urls: ["<all_urls>"] }
);

/**
 * Update the extension action badge for a given tab.
 */
function updateBadge(tabId, count, badgeLabel = "HLS") {
  const text = count > 0 ? badgeLabel : "";
  safeActionCall(() => chrome.action.setBadgeText({ text, tabId }));
  safeActionCall(() => chrome.action.setBadgeBackgroundColor({ color: "#22c55e", tabId }));
}

function safeActionCall(action) {
  try {
    const result = action();
    if (result && typeof result.catch === "function") {
      result.catch(() => {});
    }
  } catch (_) {
    // The tab may have been closed between the request and the badge update.
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Cleanup: tab closed or navigated away
// ─────────────────────────────────────────────────────────────────────────────

chrome.tabs.onRemoved.addListener((tabId) => {
  chrome.storage.local.remove([streamsKey(tabId)]);
  safeActionCall(() => chrome.action.setBadgeText({ text: "", tabId }));
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading" && changeInfo.url) {
    // New page — clear old captures and badge for this tab
    chrome.storage.local.remove([streamsKey(tabId)]);
    safeActionCall(() => chrome.action.setBadgeText({ text: "", tabId }));
  }
});

// ─────────────────────────────────────────────────────────────────────────────
// Message handler (open popup from content.js badge click)
// ─────────────────────────────────────────────────────────────────────────────

chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (request && request.action === "open_popup") {
    if (chrome.action && typeof chrome.action.openPopup === "function") {
      const windowId = sender?.tab?.windowId;
      const options  = windowId ? { windowId } : {};

      chrome.action
        .openPopup(options)
        .then(() => sendResponse({ success: true }))
        .catch((err) => {
          console.warn("STU Downloader: Could not open popup:", err);
          sendResponse({ success: false, error: err.message });
        });
      return true; // keep channel open for async response
    } else {
      sendResponse({ success: false, error: "chrome.action.openPopup not supported" });
    }
  }
});

// Open getting started / backend setup page on first-time installation
chrome.runtime.onInstalled.addListener((details) => {
  if (details.reason === "install") {
    chrome.tabs.create({
      url: "https://github.com/suneththivanka128/STU_Media_Downloader#readme"
    });
  }
});
