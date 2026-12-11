// STU Media Downloader — Content Script
(function () {
  "use strict";

  const processedElements = new WeakSet();
  let contextValid = true;   // tracks if extension context is still alive
  let overlaySettings = {
    enabled: true,
    opacity: 90,
    style: "full",
    mode: "direct",
    hlsEnabled: true,
    siteRules: [],
  };

  function isSiteRuleHlsDisabled() {
    return overlaySettings.siteRules.some((rule) => {
      if (rule.hls_enabled !== false) return false;
      const match = String(rule.match || "").trim().toLowerCase();
      if (!match) return false;
      if (window.location.href.toLowerCase().includes(match)) return true;
      const host = window.location.hostname.toLowerCase();
      const target = match.replace(/^https?:\/\//, "").replace(/\/.*$/, "");
      return host === target || host.endsWith(`.${target}`);
    });
  }

  function applyBadgeSettings(settings) {
    if (!settings) return;
    overlaySettings = {
      enabled: settings.overlay_badge_enabled !== false,
      opacity: Math.max(20, Math.min(100, Number(settings.overlay_badge_opacity) || 90)),
      style: settings.overlay_badge_style === "compact" ? "compact" : "full",
      mode: settings.overlay_badge_mode === "all" ? "all" : "direct",
      hlsEnabled: settings.hls_detection_enabled !== false,
      siteRules: Array.isArray(settings.site_rules) ? settings.site_rules : [],
    };

    document.querySelectorAll(".smd-overlay-badge").forEach((badge) => badge.remove());

    if (overlaySettings.enabled) {
      document.querySelectorAll("video").forEach((video) => processedElements.delete(video));
      requestAnimationFrame(() => scanMediaElements());
    }
  }

  try {
    chrome.storage.local.get(["userSettings"], (result) => {
      if (chrome.runtime.lastError) return;
      applyBadgeSettings(result.userSettings);
    });

    if (chrome.storage.onChanged) {
      chrome.storage.onChanged.addListener((changes, areaName) => {
        if (areaName === "local" && changes.userSettings) {
          applyBadgeSettings(changes.userSettings.newValue);
        }
      });
    }
  } catch (_) {}

  // Helper: safely check if extension context is still valid
  function isExtensionAlive() {
    try {
      // Accessing chrome.runtime.id throws if context is invalidated
      return !!(chrome && chrome.runtime && chrome.runtime.id);
    } catch (_) {
      return false;
    }
  }

  function showToast(message, isSuccess = true) {
    try {
      const existing = document.querySelector(".smd-toast");
      if (existing) existing.remove();

      const toast = document.createElement("div");
      toast.className = "smd-toast";
      const iconEl = document.createElement("span");
      iconEl.textContent = isSuccess ? "⚡" : "⚠️";
      const msgEl = document.createElement("span");
      msgEl.textContent = message; // textContent: page titles/URLs can never inject HTML
      toast.append(iconEl, document.createTextNode(" "), msgEl);
      document.body.appendChild(toast);

      setTimeout(() => {
        toast.style.animation = "smd-fade-out 0.3s forwards";
        setTimeout(() => toast.remove(), 300);
      }, 3500);
    } catch (_) {
      // Page may have unloaded — silently ignore
    }
  }

  function handleBadgeClick(mediaEl, e) {
    e.preventDefault();
    e.stopPropagation();

    // If extension context was invalidated (e.g. after reload), show helpful message
    if (!contextValid || !isExtensionAlive()) {
      showToast("⚠️ Extension was reloaded — please refresh this page!", false);
      return;
    }

    let mediaUrl    = mediaEl.currentSrc || mediaEl.src || "";
    let isBlobUrl   = !mediaUrl || mediaUrl.startsWith("blob:") || mediaUrl.startsWith("data:");

    if (isBlobUrl) {
      // Check if child <source> elements have real stream URLs
      const sources = mediaEl.querySelectorAll("source");
      for (const s of sources) {
        if (s.src && !s.src.startsWith("blob:") && !s.src.startsWith("data:")) {
          mediaUrl = s.src;
          isBlobUrl = false;
          break;
        }
      }
    }

    // If the video is served via HLS/MSE (blob: URL), the real stream URL is
    // NOT in the <video> element. background.js intercepts the .ts/.m3u8 network
    // requests and stores the constructed M3U8 URL in per-tab storage.
    // We store the page URL as referer and flag this as an HLS page so that
    // the popup skips the /info scan and instead shows the captured streams.
    if (isBlobUrl) {
      mediaUrl = window.location.href;
    }
    const pageTitle = document.title || "Web Video";

    // Store detected media in chrome storage for the popup to read
    try {
      chrome.storage.local.set(
        {
          detectedMedia: {
            url:       mediaUrl,
            pageUrl:   window.location.href,
            title:     pageTitle,
            timestamp: Date.now(),
            isHLSPage: isBlobUrl,   // ← popup uses this to skip /info scan
          },
        },
        () => {
          // Check for runtime errors after callback
          if (chrome.runtime.lastError) {
            showToast("⚠️ Extension error — try refreshing the page.", false);
            return;
          }

          // Automatically trigger the extension popup to open via background worker
          try {
            chrome.runtime.sendMessage({ action: "open_popup" }, (response) => {
              if (chrome.runtime.lastError || (response && !response.success)) {
                // If browser restrictions prevented automatic popup, notify user
                showToast(`⚡ Link captured (${pageTitle.slice(0, 25)}...)! Click extension icon.`);
              } else {
                showToast(`⚡ Opening STU Downloader...`);
              }
            });
          } catch (_) {
            showToast(`⚡ Link captured (${pageTitle.slice(0, 25)}...)! Click extension icon.`);
          }
        }
      );
    } catch (err) {
      if (err.message && err.message.includes("Extension context invalidated")) {
        contextValid = false;
        showToast("⚠️ Extension reloaded — please refresh this page!", false);
      } else {
        // Fallback: copy URL to clipboard so user doesn't lose it
        showToast(`📋 Open extension & paste: ${mediaUrl.slice(0, 35)}...`);
      }
    }
  }

  function attachBadge(video) {
    if (processedElements.has(video)) return;
    processedElements.add(video);
    if (!overlaySettings.enabled) return;

    let directUrl = video.currentSrc || video.src || "";
    if (!directUrl) {
      const source = Array.from(video.querySelectorAll("source"))
        .find((item) => item.src && /^https?:\/\//i.test(item.src));
      directUrl = source ? source.src : "";
    }
    const isDirect = /^https?:\/\//i.test(directUrl) && !/\.m3u8(?:\?|$)/i.test(directUrl);
    const hlsAllowed = overlaySettings.hlsEnabled &&
      !isSiteRuleHlsDisabled();
    if (!isDirect && !hlsAllowed) return;

    // Skip tiny videos / thumbnails / ads (< 120px)
    const rect = video.getBoundingClientRect();
    if (rect.width > 0 && rect.width < 140 && rect.height > 0 && rect.height < 140) {
      return;
    }

    const parent = video.parentElement || video.parentNode;
    if (!parent) return;

    // Ensure parent has position relative or absolute
    const computedStyle = window.getComputedStyle(parent);
    if (computedStyle.position === "static") {
      parent.classList.add("smd-badge-container");
    }

    // Create badge
    const badge = document.createElement("div");
    badge.className = "smd-overlay-badge";
    if (overlaySettings.style === "compact") badge.classList.add("smd-compact");
    badge.style.setProperty("opacity", String(overlaySettings.opacity / 100), "important");
    badge.innerHTML = overlaySettings.style === "compact"
      ? `<span class="smd-icon">↓</span>`
      : `<span class="smd-icon">⚡</span><span>Download</span>`;
    badge.title = "Download with STU Media Downloader";

    badge.addEventListener("click", (e) => handleBadgeClick(video, e));

    parent.appendChild(badge);
  }

  function scanMediaElements() {
    // Stop scanning if context was invalidated
    if (!contextValid) return;
    try {
      const videos = document.querySelectorAll("video");
      videos.forEach((v) => attachBadge(v));
    } catch (_) {}
  }

  // Initial scan & MutationObserver for dynamically loaded players
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", scanMediaElements);
  } else {
    scanMediaElements();
  }

  const observer = new MutationObserver((mutations) => {
    // Disconnect observer if extension context was invalidated
    if (!contextValid || !isExtensionAlive()) {
      contextValid = false;
      observer.disconnect();
      return;
    }
    let shouldScan = false;
    for (const m of mutations) {
      if (m.addedNodes.length) {
        shouldScan = true;
        break;
      }
    }
    if (shouldScan) {
      requestAnimationFrame(scanMediaElements);
    }
  });

  observer.observe(document.body, { childList: true, subtree: true });
})();
