function getYouTubeVideoId() {
  try {
    const url = new URL(window.location.href);
    if (url.hostname === "youtu.be") {
      return url.pathname.slice(1).split("/")[0];
    }
    if (url.pathname.startsWith("/shorts/")) {
      return url.pathname.split("/")[2];
    }
    return url.searchParams.get("v");
  } catch (e) {
    return null;
  }
}

function toIsoDateOrNull(rawDate) {
  if (!rawDate || typeof rawDate !== "string") return null;
  const trimmed = rawDate.trim();
  if (!trimmed) return null;
  const parsed = new Date(trimmed);
  if (isNaN(parsed.getTime())) return null;
  return parsed.toISOString();
}

function getYouTubePublishedDate() {
  // 1. Meta tag itemprop="uploadDate" or "datePublished"
  const meta =
    document.querySelector('meta[itemprop="uploadDate"]') ||
    document.querySelector('meta[itemprop="datePublished"]');
  if (meta) {
    const iso = toIsoDateOrNull(meta.getAttribute("content"));
    if (iso) return iso;
  }

  // 2. JSON-LD script on the page (uploadDate field)
  const ldScripts = document.querySelectorAll('script[type="application/ld+json"]');
  const findUploadDate = (obj) => {
    if (!obj || typeof obj !== "object") return null;
    if (typeof obj.uploadDate === "string") return obj.uploadDate;
    if (Array.isArray(obj)) {
      for (const item of obj) {
        const found = findUploadDate(item);
        if (found) return found;
      }
    }
    if (Array.isArray(obj["@graph"])) {
      for (const item of obj["@graph"]) {
        const found = findUploadDate(item);
        if (found) return found;
      }
    }
    return null;
  };
  for (const s of ldScripts) {
    try {
      const data = JSON.parse(s.textContent || s.innerText || "");
      const raw = findUploadDate(data);
      const iso = toIsoDateOrNull(raw);
      if (iso) return iso;
    } catch (e) {}
  }

  // 3. ytInitialPlayerResponse microformat uploadDate
  const html = document.documentElement ? document.documentElement.innerHTML : "";
  const microMatch =
    html.match(/"playerMicroformatRenderer":\{[\s\S]*?"uploadDate":"([^"]+)"/) ||
    html.match(/"uploadDate":"([^"]+)"/);
  if (microMatch && microMatch[1]) {
    const iso = toIsoDateOrNull(microMatch[1]);
    if (iso) return iso;
  }

  console.log("[Dialectic YT] no upload date found");
  return null;
}

function cleanTranscriptText(rawText) {
  if (!rawText || typeof rawText !== "string") return null;
  const beforeLen = rawText.length;

  const lines = rawText.split(/\r?\n/);
  const keptLines = [];
  const timestampOnlyRe = /^\d{1,2}:\d{2}(?::\d{2})?$/;
  const leadingTimestampRe = /^\s*\d{1,2}:\d{2}(?::\d{2})?\s+/;
  const chapterHeadingRe = /^(?:chapter\s+\d+\b.*|section\s+\d+\b.*|part\s+\d+\b.*)/i;

  for (const line of lines) {
    let trimmed = line.trim();
    if (!trimmed) continue;
    if (trimmed === "Search transcript" || trimmed === "Transcript") continue;
    if (timestampOnlyRe.test(trimmed)) continue;

    // Remove chapter heading lines (e.g. "Chapter 1: ...")
    if (!leadingTimestampRe.test(trimmed) && chapterHeadingRe.test(trimmed)) {
      continue;
    }

    // Remove timestamps at the start of lines (0:12, 1:05, 12:34, 1:02:45)
    trimmed = trimmed.replace(leadingTimestampRe, "").trim();
    if (!trimmed) continue;

    keptLines.push(trimmed);
  }

  const cleaned = keptLines.join(" ").replace(/\s+/g, " ").trim();
  if (!cleaned) return null;

  console.log(`[Dialectic YT] Transcript chars: before=${beforeLen}, after=${cleaned.length}`);
  console.log(`[Dialectic YT] First 300 chars: ${cleaned.slice(0, 300)}`);
  return cleaned;
}

function readTranscriptFromDOM() {
  // Prefer segment nodes directly (excludes chapter header elements)
  const selectors = [
    "ytd-transcript-segment-renderer .segment-text",
    "ytd-transcript-segment-renderer yt-formatted-string.segment-text",
    "transcript-segment-view-model",
    "ytd-transcript-segment-renderer",
  ];
  for (const sel of selectors) {
    const nodes = document.querySelectorAll(sel);
    if (nodes && nodes.length > 0) {
      const rawJoined = Array.from(nodes)
        .map((n) => (n.innerText || n.textContent || "").trim())
        .filter(Boolean)
        .join("\n");
      const cleaned = cleanTranscriptText(rawJoined);
      if (cleaned && cleaned.length > 30) {
        return cleaned;
      }
    }
  }

  // Fallback: read transcript engagement panel body, stripping chapter headings (lines without timestamps before/between segments)
  const panel = document.querySelector(
    'ytd-engagement-panel-section-list-renderer[target-id="engagement-panel-searchable-transcript"] #body, ytd-transcript-renderer #body'
  );
  if (panel && panel.innerText) {
    const rawPanel = panel.innerText;
    const rawLines = rawPanel.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    const timestampOnlyRe = /^\d{1,2}:\d{2}(?::\d{2})?$/;
    const spokenLines = [];
    let expectingSpokenLine = false;

    for (const l of rawLines) {
      if (l === "Search transcript" || l === "Transcript") continue;
      if (timestampOnlyRe.test(l)) {
        expectingSpokenLine = true;
        continue;
      }
      if (/^\d{1,2}:\d{2}(?::\d{2})?\s+/.test(l)) {
        spokenLines.push(l);
        expectingSpokenLine = false;
        continue;
      }
      // Lines without a preceding/inline timestamp (e.g. chapter titles) are skipped
      if (expectingSpokenLine) {
        spokenLines.push(l);
        expectingSpokenLine = false;
      }
    }

    const cleaned = cleanTranscriptText(
      spokenLines.length > 0 ? spokenLines.join("\n") : rawPanel
    );
    if (cleaned && cleaned.length > 30) {
      return cleaned;
    }
  }
  return null;
}

function getInnertubeApiKey() {
  const html = document.documentElement ? document.documentElement.innerHTML : "";
  const match = html.match(/"INNERTUBE_API_KEY":"([^"]+)"/);
  return match ? match[1] : null;
}

async function fetchTranscriptViaInnertube(videoId) {
  try {
    let apiKey = getInnertubeApiKey();
    if (!apiKey) {
      const pageRes = await fetch(window.location.href);
      const pageHtml = await pageRes.text();
      const match = pageHtml.match(/"INNERTUBE_API_KEY":"([^"]+)"/);
      apiKey = match ? match[1] : null;
    }
    if (!apiKey) return null;

    // Android client captionTracks URLs do not require a web PO token (pot)
    const playerRes = await fetch(
      `https://www.youtube.com/youtubei/v1/player?key=${encodeURIComponent(apiKey)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          context: {
            client: {
              clientName: "ANDROID",
              clientVersion: "20.10.38",
            },
          },
          videoId,
        }),
      }
    );
    if (!playerRes.ok) return null;

    const playerData = await playerRes.json();
    const tracks =
      playerData?.captions?.playerCaptionsTracklistRenderer?.captionTracks;
    if (!Array.isArray(tracks) || tracks.length === 0) return null;

    const chosen =
      tracks.find((t) => t.languageCode?.startsWith("en") && t.kind !== "asr") ||
      tracks.find((t) => t.languageCode?.startsWith("en")) ||
      tracks[0];

    if (!chosen?.baseUrl) return null;
    return await fetchTranscriptXml(chosen.baseUrl);
  } catch (e) {
    return null;
  }
}

let lastDomTranscriptVideoId = null;
let lastDomTranscriptText = null;

async function fetchTranscriptViaDomClick(videoId) {
  try {
    if (videoId && videoId === lastDomTranscriptVideoId) {
      const existing = readTranscriptFromDOM();
      if (existing) return existing;
    }

    const expandBtn = document.querySelector("#description-inline-expander #expand");
    if (expandBtn) expandBtn.click();

    await new Promise((r) => setTimeout(r, 300));

    const buttons = Array.from(
      document.querySelectorAll(
        'button[aria-label*="transcript" i], ytd-video-description-transcript-section-renderer button'
      )
    );
    const transcriptBtn = buttons.find((b) =>
      (b.getAttribute("aria-label") || b.innerText || "").toLowerCase().includes("transcript")
    );
    if (!transcriptBtn) return null;

    transcriptBtn.click();

    for (let i = 0; i < 16; i++) {
      await new Promise((r) => setTimeout(r, 250));
      const text = readTranscriptFromDOM();
      if (text && (videoId === lastDomTranscriptVideoId || text !== lastDomTranscriptText)) {
        lastDomTranscriptVideoId = videoId;
        lastDomTranscriptText = text;
        return text;
      }
    }
    return null;
  } catch (e) {
    return null;
  }
}

async function fetchTranscriptXml(url) {
  try {
    const response = await fetch(url);
    const xmlText = await response.text();
    if (!xmlText || !xmlText.trim()) return null;

    const parser = new DOMParser();
    const xmlDoc = parser.parseFromString(xmlText, "text/xml");
    let nodes = xmlDoc.getElementsByTagName("text");
    if (!nodes || nodes.length === 0) {
      // YouTube <timedtext format="3"> (common on Shorts / auto-generated captions) uses <p> tags
      nodes = xmlDoc.getElementsByTagName("p");
    }

    const rawLines = [];
    for (let i = 0; i < nodes.length; i++) {
      const lineText = (nodes[i].textContent || "")
        .replace(/&#39;/g, "'")
        .replace(/&quot;/g, '"')
        .replace(/&amp;/g, "&")
        .trim();
      if (lineText) {
        rawLines.push(lineText);
      }
    }
    return cleanTranscriptText(rawLines.join("\n"));
  } catch (e) {
    return null;
  }
}

chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (request.action === "GET_YOUTUBE_DATA") {
    (async () => {
      const videoId = getYouTubeVideoId();
      const published = getYouTubePublishedDate();

      // 1. Same-origin Innertube Android player API first (always matches current videoId)
      let transcript = null;
      if (videoId) {
        transcript = await fetchTranscriptViaInnertube(videoId);
      }

      // 2. Only reuse DOM transcript if it belongs to the same videoId
      if (!transcript && videoId && videoId === lastDomTranscriptVideoId) {
        transcript = readTranscriptFromDOM();
      }

      // 3. Fallback: click YouTube's "Show transcript" button in the DOM
      if (!transcript) {
        transcript = await fetchTranscriptViaDomClick(videoId);
      }

      if (transcript) {
        sendResponse({ transcript, published });
      } else {
        const pageText =
          document.title +
          " " +
          (document.querySelector("#description")?.innerText || "");
        sendResponse({
          transcript: null,
          published,
          pageText: pageText.slice(0, 5000),
        });
      }
    })();
    return true;
  }
});
