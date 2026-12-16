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

  const benchmarkQuestionIds = Array.from(
    { length: 13 },
    (_, index) => `rag-${String(index + 1).padStart(3, "0")}`
  );

  function normalizeBenchmarkRows(data) {
    if (!Array.isArray(data) || !data.length) return [];
    const rowsByQuestion = new Map();
    data.forEach((item) => {
      if (!item || typeof item.question_id !== "string") return;
      const match = /^rag-(\d+)$/i.exec(item.question_id.trim());
      if (!match) return;
      const questionNumber = Number(match[1]);
      if (questionNumber < 1 || questionNumber > benchmarkQuestionIds.length) return;
      const questionId = benchmarkQuestionIds[questionNumber - 1];
      if (!rowsByQuestion.has(questionId)) {
        rowsByQuestion.set(questionId, { ...item, question_id: questionId });
      }
    });
    if (!rowsByQuestion.size) return [];
    return benchmarkQuestionIds.map(
      (questionId) => rowsByQuestion.get(questionId) || { question_id: questionId }
    );
  }

  function renderChart(containerId, data, firstKey, secondKey, unit) {
    const container = document.getElementById(containerId);
    container.replaceChildren();
    if (!data.length) {
      container.appendChild(element("p", "empty-note", "No measured data available."));
      return;
    }
    const values = data.flatMap((item) =>
      [item[firstKey], item[secondKey]].filter(Number.isFinite)
    );
    const max = Math.max(...values, 0);
    data.forEach((item) => {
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
        const percentage = max > 0
          ? Math.min(100, Math.max(0, (value / max) * 100))
          : 0;
        fill.style.width = `${percentage}%`;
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
    if (!data.length) {
      container.appendChild(element("p", "empty-note", "No measured data available."));
      return;
    }
    data.forEach((item) => {
      const row = element("div", "chart-row");
      row.appendChild(element("span", "chart-label", item.question_id));
      const line = element("div", "bar-line");
      line.appendChild(element("span", "bar-name", "Saved"));
      const track = element("span", "bar-track");
      if (!Number.isFinite(item.reduction)) {
        line.appendChild(track);
        line.appendChild(element("span", "bar-value", "N/A"));
        row.appendChild(line);
        container.appendChild(row);
        return;
      }
      const fill = element("span", `bar-fill${item.reduction < 0 ? " negative" : " diet"}`);
      const percentage = Math.min(100, Math.abs(item.reduction));
      fill.style.width = `${percentage}%`;
      fill.title = `${item.reduction.toFixed(1)}% prompt-token reduction`;
      track.appendChild(fill);
      line.appendChild(track);
      line.appendChild(element("span", "bar-value tabular-nums", `${item.reduction.toFixed(1)}%`));
      row.appendChild(line);
      container.appendChild(row);
    });
  }

  function renderBenchmarkData(data, qualitySummary) {
    const rows = normalizeBenchmarkRows(data);
    renderChart("prompt-chart", rows, "normal_prompt", "diet_prompt", " tokens");
    renderChart("total-chart", rows, "normal_total", "diet_total", " tokens");
    renderChart("latency-chart", rows, "normal_latency", "diet_latency", " s");
    const reductionData = rows.map((item) => ({
      question_id: item.question_id,
      reduction: Number.isFinite(item.normal_prompt) &&
        Number.isFinite(item.diet_prompt) &&
        item.normal_prompt > 0
        ? ((item.normal_prompt - item.diet_prompt) / item.normal_prompt) * 100
        : null,
    }));
    renderReductionChart(reductionData);
    renderAnswerQuality(qualitySummary || {}, rows);
  }

  function renderQualityCases(rows) {
    const container = document.getElementById("quality-case-list");
    container.replaceChildren();
    rows.forEach((item) => {
      const row = element("div", "quality-case-row");
      row.appendChild(element("span", "chart-label", item.question_id));

      const pair = element("div", "bar-pair quality-score-pair");
      [["judge_normal_score", "Normal", false], ["judge_diet_score", "Diet", true]]
        .forEach(([key, label, isDiet]) => {
          const line = element("div", "bar-line");
          line.appendChild(element("span", "bar-name", label));
          const track = element("span", "bar-track");
          const score = item[key];
          if (Number.isFinite(score) && score >= 1 && score <= 5) {
            const fill = element("span", `bar-fill${isDiet ? " diet" : ""}`);
            fill.style.width = `${(score / 5) * 100}%`;
            track.appendChild(fill);
          }
          line.appendChild(track);
          line.appendChild(element(
            "span",
            "bar-value",
            Number.isFinite(score) ? `${score.toFixed(1)}/5` : "N/A"
          ));
          pair.appendChild(line);
        });
      row.appendChild(pair);

      const retention = element("div", "quality-retention");
      retention.appendChild(element("span", "quality-field-label", "Automated retention"));
      const similarity = item.auto_similarity_score;
      retention.appendChild(element(
        "strong",
        "",
        Number.isFinite(similarity) ? `${similarity.toFixed(1)}%` : "N/A"
      ));
      row.appendChild(retention);

      const verdict = element("div", "quality-verdict");
      verdict.appendChild(element("span", "quality-field-label", "Verdict"));
      const verdictLabels = {
        diet_wins: "Diet wins",
        tie: "Tie",
        normal_wins: "Normal wins",
      };
      const verdictBadge = element(
        "span",
        `verdict-badge ${item.judge_verdict || ""}`,
        verdictLabels[item.judge_verdict] || "N/A"
      );
      if (item.judge_rationale) verdictBadge.title = item.judge_rationale;
      verdict.appendChild(verdictBadge);
      row.appendChild(verdict);
      container.appendChild(row);
    });
  }

  function renderAnswerQuality(summary, rows) {
    const evaluatedCount = Number(summary.evaluated_count) || 0;
    const judgeEvaluatedCount = Number(summary.judge_evaluated_count) || 0;
    const totalCases = Number(summary.total_cases) || 0;
    document.getElementById("quality-evaluated-count").textContent =
      `${evaluatedCount} / ${totalCases} evaluated`;
    document.getElementById("quality-evaluation-overview").textContent =
      `${evaluatedCount} / ${totalCases}`;
    document.getElementById("quality-evaluation-overview-status").textContent =
      `${judgeEvaluatedCount} judge scored · ${Number(summary.failed_count) || 0} failed`;

    const emptyMessage = document.getElementById("quality-empty-message");
    const content = document.getElementById("quality-content");
    emptyMessage.hidden = evaluatedCount > 0;
    content.hidden = evaluatedCount === 0;
    emptyMessage.textContent = totalCases
      ? "No benchmark answers have been evaluated yet. Run an evaluation to compare automated retention and judge scores."
      : "No benchmark cases are available for answer-quality evaluation.";
    if (evaluatedCount === 0) return;

    const formatPercentage = (value) =>
      Number.isFinite(value) ? `${value.toFixed(1)}%` : "N/A";
    const formatScore = (value) =>
      Number.isFinite(value) ? `${value.toFixed(2)}/5` : "N/A";
    document.getElementById("quality-average-retention").textContent =
      formatPercentage(summary.avg_auto_similarity);
    document.getElementById("quality-average-judge-score").textContent =
      `Normal ${formatScore(summary.avg_normal_judge_score)} · Diet ${formatScore(summary.avg_diet_judge_score)}`;
    const winTieLoss = summary.win_tie_loss || {};
    document.getElementById("quality-win-tie-loss").textContent =
      `Diet wins ${Number(winTieLoss.diet_wins) || 0} · ties ${Number(winTieLoss.ties) || 0} · Normal wins ${Number(winTieLoss.normal_wins) || 0}`;
    renderQualityCases(rows);
  }

  const initialQualitySummary = document.getElementById("quality-summary-data");
  let initialQuality = {};
  try {
    initialQuality = initialQualitySummary
      ? JSON.parse(initialQualitySummary.textContent || "{}")
      : {};
  } catch (error) {
    console.error("Could not read the initial answer-quality data.", error);
  }
  renderBenchmarkData(chartData(), initialQuality);

  const benchmarkLoading = document.getElementById("benchmark-loading");
  const benchmarkEmpty = document.getElementById("benchmark-empty");
  const benchmarkError = document.getElementById("benchmark-error");
  const benchmarkErrorMessage = document.getElementById("benchmark-error-message");
  const benchmarkSelector = document.getElementById("benchmark-run-selector");
  const benchmarkRunLabel = document.getElementById("benchmark-run-label");
  let isLoading = false;

  function setBenchmarkLoading(value) {
    isLoading = value;
    benchmarkLoading.hidden = !isLoading;
  }

  async function fetchBenchmarkJSON(url) {
    let response;
    try {
      response = await fetch(url, {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
    } catch (error) {
      throw new Error("Could not reach the benchmark API. Check that the server is running and retry.");
    }
    let payload;
    try {
      payload = await response.json();
    } catch (error) {
      throw new Error("The benchmark API returned invalid JSON.");
    }
    if (!response.ok) {
      throw new Error(payload.error || payload.detail || `Benchmark request failed (${response.status}).`);
    }
    return payload;
  }

  async function postBenchmarkJSON(url) {
    let response;
    try {
      response = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken(),
        },
        body: JSON.stringify({}),
      });
    } catch (error) {
      throw new Error("Could not reach the answer-quality evaluation API.");
    }
    let payload;
    try {
      payload = await response.json();
    } catch (error) {
      throw new Error(
        response.ok
          ? "The answer-quality API returned invalid JSON."
          : `The evaluation request failed (${response.status}).`
      );
    }
    if (!response.ok) {
      throw new Error(payload.error || payload.detail || `Evaluation request failed (${response.status}).`);
    }
    return payload;
  }

  function setBenchmarkError(message) {
    setBenchmarkLoading(false);
    benchmarkEmpty.hidden = true;
    benchmarkErrorMessage.textContent = message;
    benchmarkError.hidden = false;
  }

  function updateSummaryCards(summary) {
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
  }

  function renderBenchmarkRun(payload) {
    if (!payload.run || payload.run.status !== "completed" || !Array.isArray(payload.charts)) {
      throw new Error("The selected benchmark run is unavailable or incomplete.");
    }
    renderBenchmarkData(payload.charts, payload.quality_summary || {});
    benchmarkRunLabel.textContent =
      `Run #${payload.run.id} · ${new Date(payload.run.created_at).toLocaleString()}`;
    updateSummaryCards(payload.run.summary || {});
    benchmarkEmpty.hidden = true;
    benchmarkError.hidden = true;
  }

  async function loadBenchmarkRun(runId) {
    setBenchmarkLoading(true);
    benchmarkLoading.textContent = "Loading benchmark insights…";
    benchmarkEmpty.hidden = true;
    benchmarkError.hidden = true;
    if (benchmarkSelector) benchmarkSelector.disabled = true;
    try {
      const payload = await fetchBenchmarkJSON(`/api/benchmarks/${encodeURIComponent(runId)}/`);
      renderBenchmarkRun(payload);
    } catch (error) {
      setBenchmarkError(error.message);
    } finally {
      setBenchmarkLoading(false);
      if (benchmarkSelector) benchmarkSelector.disabled = false;
    }
  }

  function renderEmptyState(runs) {
    const incompleteRuns = runs.filter((run) => run.status !== "completed").length;
    renderBenchmarkData([], {});
    updateSummaryCards({});
    benchmarkRunLabel.textContent = "No completed benchmark runs";
    setBenchmarkLoading(false);
    benchmarkError.hidden = true;
    benchmarkEmpty.textContent = incompleteRuns
      ? "No benchmark results available. Finish the incomplete benchmark run to view insights."
      : "No benchmark results available. Run a benchmark to view insights.";
    benchmarkEmpty.hidden = false;
  }

  function updateRunSelector(runs) {
    const control = document.getElementById("benchmark-run-control");
    if (!benchmarkSelector) return "";
    const selected = benchmarkSelector.value;
    benchmarkSelector.replaceChildren();
    const emptyOption = element("option", "", runs.length ? "No completed runs" : "No benchmark runs");
    emptyOption.value = "";
    emptyOption.disabled = true;
    benchmarkSelector.appendChild(emptyOption);
    runs.forEach((run) => {
      const option = element(
        "option",
        "",
        `Run #${run.id} · ${new Date(run.created_at).toLocaleString()} · ${run.status} · ${run.result_count} results`
      );
      option.value = String(run.id);
      option.disabled = run.status !== "completed";
      benchmarkSelector.appendChild(option);
    });
    if (control) control.hidden = runs.length < 2;
    return selected;
  }

  let latestCompletedRunId = benchmarkSelector
    ? benchmarkSelector.dataset.latestRunId || ""
    : "";
  let refreshInProgress = false;

  async function refreshBenchmarkRuns() {
    if (refreshInProgress) return;
    refreshInProgress = true;
    setBenchmarkLoading(true);
    benchmarkLoading.textContent = "Loading benchmark insights…";
    benchmarkError.hidden = true;
    const previousLatest = latestCompletedRunId;
    const selectedBeforeRefresh = benchmarkSelector ? benchmarkSelector.value : "";
    try {
      const payload = await fetchBenchmarkJSON("/api/benchmarks/");
      if (!Array.isArray(payload.runs)) {
        throw new Error("The benchmark API returned an invalid run list.");
      }
      const latestId = payload.latest_completed_run_id
        ? String(payload.latest_completed_run_id)
        : "";
      const existingSelection = updateRunSelector(payload.runs);
      const followLatest = !previousLatest || selectedBeforeRefresh === previousLatest;
      let selectedRunId = followLatest ? latestId : existingSelection;
      const selectedRun = payload.runs.find((run) => String(run.id) === selectedRunId);
      if (!selectedRun || selectedRun.status !== "completed") {
        selectedRunId = latestId;
      }
      latestCompletedRunId = latestId;
      if (benchmarkSelector) {
        benchmarkSelector.dataset.latestRunId = latestId;
        benchmarkSelector.value = selectedRunId;
      }
      if (selectedRunId) {
        await loadBenchmarkRun(selectedRunId);
      } else {
        renderEmptyState(payload.runs);
      }
    } catch (error) {
      setBenchmarkError(error.message);
    } finally {
      setBenchmarkLoading(false);
      refreshInProgress = false;
    }
  }

  if (benchmarkSelector) {
    benchmarkSelector.addEventListener("change", () => {
      if (benchmarkSelector.value) loadBenchmarkRun(benchmarkSelector.value);
    });
  }
  const qualityRunButton = document.getElementById("run-quality-evaluation");
  qualityRunButton.addEventListener("click", async () => {
    const runId = benchmarkSelector && benchmarkSelector.value
      ? benchmarkSelector.value
      : latestCompletedRunId;
    const statusMessage = document.getElementById("quality-run-status");
    const spinner = document.getElementById("quality-evaluation-spinner");
    const buttonText = document.getElementById("quality-evaluation-button-text");
    if (!runId) {
      statusMessage.className = "status-message error";
      statusMessage.textContent = "Run a benchmark before evaluating answer quality.";
      statusMessage.hidden = false;
      return;
    }

    qualityRunButton.disabled = true;
    spinner.hidden = false;
    buttonText.textContent = "Evaluating…";
    statusMessage.className = "status-message";
    statusMessage.textContent = "Scoring automated retention and asking the judge to compare answers…";
    statusMessage.hidden = false;
    try {
      const payload = await postBenchmarkJSON(
        `/api/benchmarks/${encodeURIComponent(runId)}/evaluate-quality/`
      );
      renderBenchmarkRun(payload);
      const failedCount = Number(
        payload.quality_summary && payload.quality_summary.failed_count
      ) || 0;
      statusMessage.className = failedCount
        ? "status-message error"
        : "status-message";
      statusMessage.textContent = failedCount
        ? `Automated retention was calculated, but the judge failed for ${failedCount} case(s). Retry to evaluate them.`
        : `Answer quality evaluated for ${
          payload.quality_summary && payload.quality_summary.evaluated_count || 0
        } case(s).`;
    } catch (error) {
      statusMessage.className = "status-message error";
      statusMessage.textContent = error.message || "Answer-quality evaluation failed.";
    } finally {
      qualityRunButton.disabled = false;
      spinner.hidden = true;
      buttonText.textContent = "Run evaluation";
    }
  });
  document.getElementById("benchmark-retry").addEventListener("click", refreshBenchmarkRuns);
  refreshBenchmarkRuns();
  window.setInterval(refreshBenchmarkRuns, 30000);
  loadHistory();
})();
