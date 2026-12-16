(function () {
  "use strict";

  const form = document.getElementById("query-form");
  const submitButton = document.getElementById("submit-query");
  const queryStatus = document.getElementById("query-status");
  const resultsContainer = document.getElementById("query-results");
  const historyList = document.getElementById("history-list");
  const historySearch = document.getElementById("history-search");

  function csrfToken() {
    const cookie = document.cookie.split("; ").find((item) => item.startsWith("csrftoken="));
    return cookie ? decodeURIComponent(cookie.split("=")[1]) : "";
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function addMetric(pills, label, value, suffix) {
    if (value === null || value === undefined || value === "") return;
    const shown = typeof value === "number" ? value.toFixed(2) : value;
    pills.appendChild(element("span", "metric-pill", `${label}: ${shown}${suffix || ""}`));
  }

  function renderChunks(details, title) {
    const section = element("details");
    const count = Array.isArray(details) ? details.length : 0;
    section.appendChild(element("summary", "", `${title} (${count})`));
    (details || []).forEach((item) => section.appendChild(element("div", "chunk", item.content || "")));
    return section;
  }

  function renderPipeline(name, result) {
    const card = element("article", "result-card");
    const heading = element("h3");
    heading.appendChild(element("span", "", name));
    card.appendChild(heading);
    if (result.error) {
      card.appendChild(element("p", "answer-text", result.error));
      return card;
    }

    card.appendChild(element("p", "answer-text", result.answer || "No answer returned."));
    const metrics = result.metrics || {};
    const usage = metrics.token_usage || {};
    const pills = element("div", "metric-pills");
    addMetric(pills, "Prompt tokens", usage.prompt_tokens);
    addMetric(pills, "Completion tokens", usage.completion_tokens);
    addMetric(pills, "Total tokens", usage.total_tokens);
    addMetric(pills, "Context tokens", metrics.original_tokens);
    addMetric(pills, "Compressed context tokens", metrics.compressed_tokens);
    addMetric(pills, "Context reduction", metrics.reduction_percentage, "%");
    addMetric(pills, "Compression ratio", metrics.compression_ratio);
    addMetric(pills, "Tokens saved", metrics.tokens_saved);
    addMetric(pills, "Retrieval", metrics.retrieval_latency_seconds, "s");
    addMetric(pills, "Compression", metrics.compression_seconds, "s");
    addMetric(pills, "LLM", metrics.llm_generation_seconds, "s");
    addMetric(pills, "Total", metrics.total_response_seconds, "s");
    addMetric(pills, "Quality", metrics.manual_quality_score, "/5");
    if (!metrics.manual_quality_score) addMetric(pills, "Quality", "N/A (manual review)");
    card.appendChild(pills);

    if (metrics.retrieved_chunk_details) {
      card.appendChild(renderChunks(metrics.retrieved_chunk_details, "Retrieved context"));
    }
    if (metrics.compressed_chunk_details) {
      card.appendChild(renderChunks(metrics.compressed_chunk_details, "Compressed context"));
    }
    return card;
  }

  function renderResults(payload, target) {
    target.replaceChildren();
    const results = payload.results || {};
    if (results.normal) target.appendChild(renderPipeline("NORMAL RAG", results.normal));
    if (results.token_diet) target.appendChild(renderPipeline("TOKEN-DIET", results.token_diet));
    if (!results.normal && !results.token_diet) {
      target.appendChild(element("p", "empty-note", "No pipeline results were returned."));
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submitButton.disabled) return;
    submitButton.disabled = true;
    submitButton.textContent = "Running…";
    queryStatus.className = "status-message";
    queryStatus.textContent = "Retrieving context and generating answer…";
    resultsContainer.replaceChildren();
    try {
      const response = await fetch("/api/query/", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
        body: JSON.stringify({
          query: document.getElementById("query-input").value,
          mode: document.getElementById("query-mode").value,
          top_k: Number(document.getElementById("top-k").value),
        }),
      });
      const payload = await response.json();
      if (!response.ok && !payload.results) throw new Error(payload.error || "The query could not be completed.");
      renderResults(payload, resultsContainer);
      queryStatus.textContent = response.ok ? "Query saved to history." : "One or more pipelines failed; available results are shown.";
      if (!response.ok) queryStatus.classList.add("error");
      loadHistory();
    } catch (error) {
      queryStatus.className = "status-message error";
      queryStatus.textContent = error.message || "The request failed.";
    } finally {
      submitButton.disabled = false;
      submitButton.textContent = "Run query →";
    }
  });

  async function loadHistory(search) {
    try {
      const url = new URL("/api/history/", window.location.origin);
      if (search) url.searchParams.set("q", search);
      const response = await fetch(url, { credentials: "same-origin" });
      if (!response.ok) throw new Error("Unable to load query history.");
      const rows = await response.json();
      historyList.replaceChildren();
      if (!rows.length) {
        historyList.appendChild(element("p", "empty-note", "No saved queries found."));
        return;
      }
      rows.forEach((row) => {
        const button = element("button", "history-item");
        button.type = "button";
        button.appendChild(element("span", "history-question", row.question));
        button.appendChild(element("span", "history-meta", `${row.mode.replace("_", " ")} · ${new Date(row.created_at).toLocaleString()}`));
        button.addEventListener("click", () => {
          renderResults({ results: row.results }, resultsContainer);
          queryStatus.textContent = `Opened saved query from ${new Date(row.created_at).toLocaleString()}.`;
          document.getElementById("query-input").value = row.question;
          window.scrollTo({ top: form.offsetTop - 90, behavior: "smooth" });
        });
        historyList.appendChild(button);
      });
    } catch (error) {
      historyList.replaceChildren(element("p", "empty-note", error.message));
    }
  }

  let searchTimer;
  historySearch.addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => loadHistory(historySearch.value.trim()), 180);
  });

  function chartData() {
    const node = document.getElementById("benchmark-data");
    return node ? JSON.parse(node.textContent || "[]") : [];
  }

  function renderChart(containerId, data, firstKey, secondKey, unit) {
    const container = document.getElementById(containerId);
    container.replaceChildren();
    const valid = data.filter((item) =>
      Number.isFinite(item[firstKey]) || Number.isFinite(item[secondKey])
    );
    if (!valid.length) {
      container.appendChild(element("p", "empty-note", "No measured data available."));
      return;
    }
    const values = valid.flatMap((item) =>
      [item[firstKey], item[secondKey]].filter(Number.isFinite)
    );
    const max = Math.max(...values, 1);
    valid.slice(0, 12).forEach((item) => {
      const row = element("div", "chart-row");
      row.appendChild(element("span", "chart-label", item.question_id));
      const pair = element("div", "bar-pair");
      [[firstKey, "Normal", false], [secondKey, "Diet", true]].forEach(([key, label, isDiet]) => {
        const line = element("div", "bar-line");
        line.appendChild(element("span", "bar-name", label));
        if (!Number.isFinite(item[key])) {
          line.appendChild(element("span", "bar-track"));
          line.appendChild(element("span", "bar-value", "N/A"));
          pair.appendChild(line);
          return;
        }
        const track = element("span", "bar-track");
        const fill = element("span", `bar-fill${isDiet ? " diet" : ""}`);
        const value = Number(item[key]);
        fill.style.width = `${Math.max(1, (value / max) * 100)}%`;
        fill.title = `${label}: ${value}${unit}`;
        track.appendChild(fill);
        line.appendChild(track);
        line.appendChild(element("span", "bar-value", `${value.toFixed(1)}${unit}`));
        pair.appendChild(line);
      });
      row.appendChild(pair);
      container.appendChild(row);
    });
  }

  function renderReductionChart(data) {
    const container = document.getElementById("reduction-chart");
    container.replaceChildren();
    const valid = data.filter((item) => Number.isFinite(item.reduction));
    if (!valid.length) {
      container.appendChild(element("p", "empty-note", "No measured data available."));
      return;
    }
    const max = Math.max(...valid.map((item) => Math.abs(item.reduction)), 1);
    valid.slice(0, 12).forEach((item) => {
      const row = element("div", "chart-row");
      row.appendChild(element("span", "chart-label", item.question_id));
      const line = element("div", "bar-line");
      line.appendChild(element("span", "bar-name", "Saved"));
      const track = element("span", "bar-track");
      const fill = element("span", `bar-fill${item.reduction < 0 ? " negative" : " diet"}`);
      fill.style.width = `${Math.max(1, (Math.abs(item.reduction) / max) * 100)}%`;
      fill.title = `${item.reduction.toFixed(1)}% prompt-token reduction`;
      track.appendChild(fill);
      line.appendChild(track);
      line.appendChild(element("span", "bar-value", `${item.reduction.toFixed(1)}%`));
      row.appendChild(line);
      container.appendChild(row);
    });
  }

  function renderBenchmarkData(data) {
    renderChart("prompt-chart", data, "normal_prompt", "diet_prompt", " tokens");
    renderChart("total-chart", data, "normal_total", "diet_total", " tokens");
    renderChart("latency-chart", data, "normal_latency", "diet_latency", " s");
    const reductionData = data.map((item) => {
      if (!Number.isFinite(item.normal_prompt) || !Number.isFinite(item.diet_prompt) || item.normal_prompt <= 0) return null;
      return { question_id: item.question_id, reduction: ((item.normal_prompt - item.diet_prompt) / item.normal_prompt) * 100 };
    }).filter(Boolean);
    renderReductionChart(reductionData);
    const qualityData = data.map((item) => ({
      question_id: item.question_id,
      normal: item.normal_quality,
      diet: item.diet_quality,
    }));
    renderChart("quality-chart", qualityData, "normal", "diet", "/5");
  }

  function renderQualitySummary(summary) {
    const evaluatedCount = Number(summary.evaluated_count) || 0;
    const emptyMessage = document.getElementById("quality-empty-message");
    const qualitySummary = document.getElementById("quality-summary");
    document.getElementById("quality-evaluated-count").textContent =
      `${evaluatedCount} evaluated`;
    document.getElementById("automated-evaluation-count").textContent =
      String(evaluatedCount);
    document.getElementById("automated-evaluation-status").textContent =
      `${Number(summary.failed_count) || 0} failed · ${Number(summary.skipped_count) || 0} skipped`;
    emptyMessage.hidden = evaluatedCount > 0;
    qualitySummary.hidden = evaluatedCount === 0;
    if (!evaluatedCount) return;

    Object.entries(summary.metrics || {}).forEach(([criterion, values]) => {
      const row = qualitySummary.querySelector(`[data-criterion="${criterion}"]`);
      if (!row) return;
      [values.normal, values.token_diet].forEach((value, index) => {
        row.querySelectorAll("strong")[index].textContent =
          Number.isFinite(value) ? `${value.toFixed(2)}/5` : "N/A";
      });
    });
    const overallRow = qualitySummary.querySelector('[data-criterion="overall"]');
    [summary.normal_overall, summary.token_diet_overall].forEach((value, index) => {
      overallRow.querySelectorAll("strong")[index].textContent =
        Number.isFinite(value) ? `${value.toFixed(2)}/5` : "N/A";
    });
    const counts = [
      `${evaluatedCount} successfully evaluated`,
      `${Number(summary.failed_count) || 0} failed`,
      `${Number(summary.skipped_count) || 0} skipped`,
    ];
    document.getElementById("quality-evaluation-counts").textContent = counts.join(" · ");
  }

  const data = chartData();
  renderBenchmarkData(data);
  const initialEvaluationSummary = document.getElementById("evaluation-summary");
  renderQualitySummary(initialEvaluationSummary
    ? JSON.parse(initialEvaluationSummary.textContent || "{}")
    : {});

  async function refreshBenchmarkData() {
    const status = document.getElementById("benchmark-refresh-status");
    try {
      const response = await fetch("/api/benchmarks/latest/", {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) throw new Error("Unable to refresh benchmark results.");
      const payload = await response.json();
      renderBenchmarkData(payload.charts || []);
      renderQualitySummary(payload.evaluation_summary || {});
      const label = document.getElementById("benchmark-run-label");
      label.textContent = payload.run
        ? `Latest run · ${new Date(payload.run.created_at).toLocaleString()}`
        : "No saved benchmark runs";
      const summary = payload.run ? payload.run.summary || {} : {};
      const formatMetric = (value, digits, suffix) =>
        Number.isFinite(value) ? `${value.toFixed(digits)}${suffix}` : "N/A";
      document.getElementById("average-prompt-reduction").textContent =
        formatMetric(summary.average_prompt_token_reduction_percentage, 1, "%");
      document.getElementById("aggregate-total-reduction").textContent =
        formatMetric(summary.aggregate_total_token_reduction_percentage, 1, "%");
      document.getElementById("average-normal-latency").textContent =
        formatMetric(summary.average_normal_latency_seconds, 2, "s");
      document.getElementById("average-token-diet-latency").textContent =
        formatMetric(summary.average_token_diet_latency_seconds, 2, "s");
      status.textContent = "";
    } catch (error) {
      status.textContent = "Could not refresh benchmark results; showing the last loaded data.";
    }
  }

  refreshBenchmarkData();
  window.setInterval(refreshBenchmarkData, 30000);
  loadHistory();
})();
