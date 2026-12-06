chrome.action.onClicked.addListener((tab) => {
  chrome.tabs.sendMessage(tab.id, { type: "ANALYZE_PAGE" });
});

chrome.runtime.onMessage.addListener(async (message, sender, sendResponse) => {
  if (message.type === "PAGE_TEXT") {
    console.log("📄 Received text from content script:", message.data.slice(0, 200));

    try {
      const response = await fetch("http://127.0.0.1:8000/analyze", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ text: message.data }),
      });

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }

      const result = await response.json();
      console.log("✅ Backend response:", result);

      sendResponse({ success: true, data: result });

    } catch (error) {
      console.error("❌ Error contacting backend:", error);
      sendResponse({ success: false, error: error.message });
    }
  }

  return true; // keep channel open for async sendResponse
});

