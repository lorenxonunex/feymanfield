/* Keep transient GET disconnects from looking like a failed render.
   Media elements and status polling routinely cancel/reopen requests while
   the GPU job continues. POST requests are intentionally never retried. */
(() => {
  if (window.__feymanfieldReliableFetch) return;
  window.__feymanfieldReliableFetch = true;
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, init = {}) => {
    const method = String(init.method || (input instanceof Request ? input.method : "GET")).toUpperCase();
    const retryable = method === "GET";
    let lastError;
    for (let attempt = 0; attempt < 4; attempt++) {
      try {
        const response = await originalFetch(input, init);
        if (!retryable || ![502, 503, 504].includes(response.status) || attempt === 3) return response;
      } catch (error) {
        lastError = error;
        if (!retryable || attempt === 3) throw error;
      }
      await new Promise(resolve => setTimeout(resolve, 750 * (attempt + 1)));
    }
    throw lastError || new Error("No se pudo conectar con FeymanField.");
  };

})();
