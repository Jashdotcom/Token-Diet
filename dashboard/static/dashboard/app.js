(function () {
  "use strict";

  const form = document.getElementById("query-form");
  const submitButton = document.getElementById("submit-query");
  const queryStatus = document.getElementById("query-status");
  const resultsContainer = document.getElementById("query-results");
  const historyList = document.getElementById("history-list");
  const historySearch = document.getElementById("history-search");

  function setTextContent(target, text) {
    const node = typeof target === "string"
      ? document.getElementById(target)
      : target;
    if (node) node.textContent = text;
  }

  function csrfToken() {
    const cookie = document.cookie.split("; ").find((item) => item.startsWith("csrftoken="));
    return cookie ? decodeURIComponent(cookie.split("=")[1]) : "";
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) setTextContent(node, text);
    return node;
  }

  function addMetric(pills, label, value, suffix) {
    if (value === null || value === undefined || value === "") return;
    const shown = typeof value === "number" ? value.toFixed(2) : value;
    pills.appendChild(element("span", "metric-pill", `${label}: ${shown}${suffix || ""}`));
  }

  function appendAnswerMarkdown(target, answer) {
    const boldPattern = /\*\*([^*]+)\*\*/g;
    let cursor = 0;
    let match;
    while ((match = boldPattern.exec(answer)) !== null) {
      if (match.index > cursor) {
        target.appendChild(document.createTextNode(answer.slice(cursor, match.index)));
      }
      const strong = element("strong", "", match[1]);
      target.appendChild(strong);
      cursor = boldPattern.lastIndex;
    }
    if (cursor < answer.length) {
      target.appendChild(document.createTextNode(answer.slice(cursor)));
    }
  }

  function renderAnswer(answer, pipeline) {
    const callout = element("section", `answer-callout answer-callout-${pipeline}`);
    callout.appendChild(element("span", "answer-label", "GENERATED ANSWER"));
    const text = element("p", "answer-text");
    appendAnswerMarkdown(text, String(answer || "No answer returned."));
    callout.appendChild(text);
    return callout;
  }

  function chunkTokenCount(content) {
    const trimmed = content.trim();
    return trimmed ? trimmed.split(/\s+/).length : 0;
  }

  function chunkIdentity(item) {
    if (item.chunk_id !== null && item.chunk_id !== undefined) {
      return `id:${item.chunk_id}`;
    }
    return `index:${item.document || ""}:${item.chunk_index}`;
  }

  function renderChunks(details, title, comparisonDetails, isRetrieved) {
    const items = Array.isArray(details) ? details : [];
    const comparisonItems = Array.isArray(comparisonDetails) ? comparisonDetails : [];
    const comparisonByIdentity = new Map(
      comparisonItems.map((item) => [chunkIdentity(item), item])
    );
    const section = element("details", "context-details");
    const summary = element("summary");
    const summaryHeading = element("span", "context-summary-heading");
    const totalTokens = items.reduce(
      (total, item) => total + chunkTokenCount(String(item.content || "")),
      0
    );
    summaryHeading.appendChild(element("span", "", title));
    summaryHeading.appendChild(
      element("span", "context-summary-count", `${items.length} chunks · ${totalTokens} tokens`)
    );
    summary.appendChild(summaryHeading);

    const previewText = items.length
      ? String(items[0].content || "").replace(/\s+/g, " ").trim()
      : "No chunks returned.";
    const preview = element(
      "span",
      "context-summary-preview",
      previewText.length > 120 ? `${previewText.slice(0, 120)}…` : previewText
    );
    if (items.length) preview.title = String(items[0].content || "");
    summary.appendChild(preview);
    section.appendChild(summary);

    const tabs = element("div", "chunk-tabs");
    tabs.setAttribute("role", "group");
    tabs.setAttribute("aria-label", `${title} chunks`);
    const chunkPanel = element("div", "chunk-panel");
    section.appendChild(tabs);
    section.appendChild(chunkPanel);

    function selectChunk(selectedIndex, buttons) {
      buttons.forEach((button, index) => {
        button.setAttribute("aria-pressed", index === selectedIndex ? "true" : "false");
      });

      const item = items[selectedIndex];
      const content = String(item.content || "");
      const retrievalRank = selectedIndex + 1;
      const sourceChunkIndex = Number.isInteger(item.chunk_index)
        ? `Chunk #${item.chunk_index + 1}`
        : "Source chunk position unavailable";
      const header = element("div", "chunk-header");
      header.appendChild(element("span", "chunk-index", `Result #${retrievalRank}`));
      header.appendChild(
        element(
          "span",
          "chunk-source",
          `${item.document || "Unknown document"} · ${sourceChunkIndex}`
        )
      );
      header.appendChild(
        element(
          "span",
          "chunk-count",
          `${chunkTokenCount(content)} tokens · ${Array.from(content).length} chars`
        )
      );

      const counterpart = comparisonByIdentity.get(chunkIdentity(item));
      const retrievedItem = isRetrieved ? item : counterpart;
      const compressedItem = isRetrieved ? counterpart : item;
      if (retrievedItem) {
        const retrievedTokens = chunkTokenCount(String(retrievedItem.content || ""));
        const compressedTokens = compressedItem
          ? chunkTokenCount(String(compressedItem.content || ""))
          : 0;
        const reduction = retrievedTokens
          ? Math.round((retrievedTokens - compressedTokens) / retrievedTokens * 100)
          : 0;
        const comparison = compressedItem
          ? `${retrievedTokens} → ${compressedTokens} tokens · ${reduction}% reduction`
          : `${retrievedTokens} → 0 tokens · 100% reduction (removed)`;
        header.appendChild(element("span", "chunk-comparison", comparison));
      }

      chunkPanel.replaceChildren(
        header,
        element("div", "chunk", content)
      );
    }

    const buttons = items.map((item, index) => {
      const retrievalRank = index + 1;
      const sourceChunkIndex = Number.isInteger(item.chunk_index)
        ? `Chunk #${item.chunk_index + 1}`
        : "source chunk position unavailable";
      const sourceDocument = item.document || "Unknown document";
      const button = element("button", "chunk-tab", `Chunk ${retrievalRank}`);
      button.type = "button";
      button.title = `${sourceDocument} · ${sourceChunkIndex}`;
      button.setAttribute(
        "aria-label",
        `Result #${retrievalRank}: ${sourceDocument}, ${sourceChunkIndex}`
      );
      button.setAttribute("aria-pressed", index === 0 ? "true" : "false");
      button.addEventListener("click", () => selectChunk(index, buttons));
      tabs.appendChild(button);
      return button;
    });

    if (items.length) {
      selectChunk(0, buttons);
    } else {
      chunkPanel.appendChild(element("p", "empty-note", "No chunks available."));
    }
    return section;
  }

  function renderPipeline(name, result) {
    const card = element("article", "result-card");
    const heading = element("h3");
    heading.appendChild(element("span", "", name));
    card.appendChild(heading);
    if (result.error) {
      card.appendChild(element("p", "pipeline-error", result.error));
      return card;
    }

    const answerVariant = name === "NORMAL RAG" ? "normal" : "token-diet";
    card.appendChild(renderAnswer(result.answer, answerVariant));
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

    const retrievedChunks = metrics.retrieved_chunk_details || [];
    const compressedChunks = metrics.compressed_chunk_details || [];
    if (metrics.retrieved_chunk_details) {
      card.appendChild(
        renderChunks(retrievedChunks, "Retrieved context", compressedChunks, true)
      );
    }
    if (metrics.compressed_chunk_details) {
      card.appendChild(
        renderChunks(compressedChunks, "Compressed context", retrievedChunks, false)
      );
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
    setTextContent(submitButton, "Running…");
    queryStatus.className = "status-message";
    setTextContent(queryStatus, "Retrieving context and generating answer…");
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
      setTextContent(
        queryStatus,
        response.ok
          ? "Query saved to history."
          : "One or more pipelines failed; available results are shown."
      );
      if (!response.ok) queryStatus.classList.add("error");
      loadHistory();
    } catch (error) {
      queryStatus.className = "status-message error";
      setTextContent(queryStatus, error.message || "The request failed.");
    } finally {
      submitButton.disabled = false;
      setTextContent(submitButton, "Run query →");
    }
  });

  function formatHistoryTimestamp(timestamp) {
    return new Date(timestamp).toLocaleString("en-GB", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    });
  }

  async function loadHistory(search) {
    try {
      const url = new URL("/api/history/", window.location.origin);
      if (search) url.searchParams.set("q", search);
      const response = await fetch(url, { credentials: "same-origin" });
      if (!response.ok) throw new Error("Unable to load query history.");
      const rows = await response.json();
      const seenQueries = new Set();
      const uniqueRows = rows.filter((row) => {
        const normalizedQuestion = String(row.question || "")
          .trim()
          .replace(/\s+/g, " ")
          .toLowerCase();
        const key = JSON.stringify([row.mode, normalizedQuestion]);
        if (seenQueries.has(key)) return false;
        seenQueries.add(key);
        return true;
      });
      historyList.replaceChildren();
      if (!uniqueRows.length) {
        historyList.appendChild(element("p", "empty-note", "No saved queries found."));
        return;
      }
      uniqueRows.forEach((row) => {
        const button = element("button", "history-item");
        button.type = "button";
        button.appendChild(element("span", "history-question", row.question));
        button.appendChild(
          element(
            "span",
            "history-meta",
            `${row.mode.replace("_", " ")} · ${formatHistoryTimestamp(row.created_at)}`
          )
        );
        button.addEventListener("click", () => {
          renderResults({ results: row.results }, resultsContainer);
          setTextContent(
            queryStatus,
            `Opened saved query from ${formatHistoryTimestamp(row.created_at)}.`
          );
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

  function normalizeBenchmarkRows(data, caseQuestions) {
    if (!Array.isArray(data)) return [];
    const questionsById = new Map(
      (Array.isArray(caseQuestions) ? caseQuestions : [])
        .filter((item) => item && typeof item.case_id === "string")
        .map((item) => [item.case_id, item.question])
    );
    const rowsByQuestion = new Map();
    data.forEach((item) => {
      if (!item) return;
      const caseId = typeof item.case_id === "string" ? item.case_id : item.question_id;
      if (typeof caseId !== "string") return;
      const match = /^rag-(\d+)$/i.exec(caseId.trim());
      if (!match) return;
      const questionNumber = Number(match[1]);
      if (questionNumber < 1 || questionNumber > benchmarkQuestionIds.length) return;
      const questionId = benchmarkQuestionIds[questionNumber - 1];
      if (!rowsByQuestion.has(questionId)) {
        const question = typeof item.question === "string" && item.question.trim()
          ? item.question
          : questionsById.get(questionId);
        rowsByQuestion.set(questionId, {
          ...item,
          case_id: questionId,
          question_id: questionId,
          question: typeof question === "string" ? question : "",
        });
      }
    });
    return benchmarkQuestionIds.map(
      (questionId) => rowsByQuestion.get(questionId) || {
        case_id: questionId,
        question_id: questionId,
        question: questionsById.get(questionId) || "",
      }
    );
  }

  const benchmarkInsightsContent = document.getElementById("benchmark-insights-content");
  const benchmarkCaseRows = document.getElementById("benchmark-case-rows");
  const caseQuestionsNode = document.getElementById("benchmark-case-questions");
  const initialCaseQuestions = caseQuestionsNode
    ? JSON.parse(caseQuestionsNode.textContent || "[]")
    : [];

  function formatNumber(value, digits) {
    if (!Number.isFinite(value)) return "N/A";
    return new Intl.NumberFormat(undefined, {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(value);
  }

  function formatTokens(value) {
    return formatNumber(value, Number.isInteger(value) ? 0 : 1);
  }

  function renderInsightsSummary(summary) {
    const data = summary && typeof summary === "object" ? summary : {};
    const promptAverage = data.average_prompt_reduction_percentage;
    setTextContent(
      "insight-prompt-reduction",
      Number.isFinite(promptAverage) ? `${formatNumber(promptAverage, 1)}%` : "N/A"
    );

    const normalPrompt = data.average_normal_prompt_tokens;
    const dietPrompt = data.average_diet_prompt_tokens;
    let promptDetail = `Average prompt tokens: ${formatTokens(normalPrompt)} → ${formatTokens(dietPrompt)}`;
    if (Number.isFinite(normalPrompt) && Number.isFinite(dietPrompt)) {
      const difference = normalPrompt - dietPrompt;
      promptDetail += ` · ${formatTokens(Math.abs(difference))} ${difference < 0 ? "more" : "fewer"}`;
    }
    setTextContent("insight-prompt-average", promptDetail);

    const totalSaved = data.total_tokens_saved;
    setTextContent(
      "insight-total-tokens-saved",
      Number.isFinite(totalSaved) ? `${formatTokens(totalSaved)} tokens` : "N/A"
    );
    const promptSaved = data.prompt_tokens_saved;
    setTextContent(
      "insight-prompt-tokens-saved",
      `Prompt tokens saved: ${Number.isFinite(promptSaved) ? formatTokens(promptSaved) : "N/A"}`
    );

    const normalLatency = data.average_normal_latency_seconds;
    const dietLatency = data.average_diet_latency_seconds;
    setTextContent(
      "insight-latency-normal",
      `Normal = ${Number.isFinite(normalLatency) ? formatNumber(normalLatency, 2) : "N/A"} secs`
    );
    setTextContent(
      "insight-latency-diet",
      `Diet = ${Number.isFinite(dietLatency) ? formatNumber(dietLatency, 2) : "N/A"} secs`
    );
    const latencyChange = data.latency_change_percentage;
    const latencyDescription = !Number.isFinite(latencyChange)
      ? "N/A"
      : latencyChange > 0
        ? `${formatNumber(latencyChange, 1)}% faster`
        : latencyChange < 0
          ? `${formatNumber(Math.abs(latencyChange), 1)}% slower`
          : "No latency change";
    setTextContent("insight-latency-change", latencyDescription);

    const caseCount = Number.isInteger(data.case_count) ? data.case_count : 13;
    setTextContent(
      "insight-coverage-normal",
      `Normal = ${data.normal_completed_cases || 0}/${caseCount}`
    );
    setTextContent(
      "insight-coverage-diet",
      `Diet = ${data.diet_completed_cases || 0}/${caseCount}`
    );
    const missingCases = Array.isArray(data.cases_with_na) ? data.cases_with_na : [];
    const missingText = missingCases.length
      ? `N/A: ${missingCases.join(", ")}`
      : "All cases complete";
    const missingNode = document.getElementById("insight-na-cases");
    setTextContent(missingNode, missingText);
    if (missingNode) missingNode.title = missingText;
  }

  function appendMetricPair(cell, item, normalKey, dietKey, unit) {
    const values = element("div", "metric-pair numeric");
    const normal = item[normalKey];
    const diet = item[dietKey];
    values.appendChild(element(
      "span",
      "metric-normal",
      `Normal ${Number.isFinite(normal) ? `${formatTokens(normal)}${unit}` : "N/A"}`
    ));
    values.appendChild(element(
      "span",
      "metric-diet",
      `Diet ${Number.isFinite(diet) ? `${formatTokens(diet)}${unit}` : "N/A"}`
    ));
    cell.appendChild(values);
  }

  function appendPromptComparison(cell, item) {
    const normal = item.normal_prompt;
    const diet = item.diet_prompt;
    const values = element("div", "token-comparison-values numeric");
    values.appendChild(element(
      "span",
      "metric-normal",
      `Normal ${Number.isFinite(normal) ? formatTokens(normal) : "N/A"}`
    ));
    values.appendChild(element(
      "span",
      "metric-diet",
      `Diet ${Number.isFinite(diet) ? formatTokens(diet) : "N/A"}`
    ));
    cell.appendChild(values);
    if (!Number.isFinite(normal) || !Number.isFinite(diet)) return;

    const maximum = Math.max(normal, diet, 0);
    const bars = element("div", "token-comparison-bars");
    [["normal", normal], ["diet", diet]].forEach(([pipeline, value]) => {
      const track = element("span", "token-track");
      const fill = element("span", `token-fill ${pipeline}`);
      fill.style.width = `${maximum > 0 ? (value / maximum) * 100 : 0}%`;
      track.appendChild(fill);
      bars.appendChild(track);
    });
    cell.appendChild(bars);
  }

  function latencyDelta(normal, diet) {
    if (!Number.isFinite(normal) || !Number.isFinite(diet)) {
      return { text: "N/A", className: "na-value" };
    }
    if (normal === 0 && diet !== 0) {
      return { text: "N/A", className: "na-value" };
    }
    const change = normal === 0 ? 0 : ((normal - diet) / normal) * 100;
    if (change > 0) return { text: `${formatNumber(change, 1)}% faster`, className: "faster" };
    if (change < 0) return { text: `${formatNumber(Math.abs(change), 1)}% slower`, className: "slower" };
    return { text: "No change", className: "" };
  }

  function renderCaseBreakdown(data, caseQuestions) {
    const rows = normalizeBenchmarkRows(data, caseQuestions);
    benchmarkCaseRows.replaceChildren();
    rows.forEach((item) => {
      const row = element("tr");
      const testCase = element("td", "case-cell");
      const question = typeof item.question === "string" ? item.question.trim() : "";
      testCase.title = question || item.case_id;
      testCase.appendChild(element("span", "case-id", item.case_id));
      testCase.appendChild(element(
        "span",
        "case-question",
        question || "Question text unavailable"
      ));
      row.appendChild(testCase);

      const promptCell = element("td", "prompt-cell");
      appendPromptComparison(promptCell, item);
      row.appendChild(promptCell);

      const reduction = Number.isFinite(item.normal_prompt) &&
        Number.isFinite(item.diet_prompt) &&
        item.normal_prompt > 0
        ? ((item.normal_prompt - item.diet_prompt) / item.normal_prompt) * 100
        : null;
      const savedCell = element("td", "numeric");
      savedCell.appendChild(element(
        "span",
        reduction === null
          ? "saved-badge na-value"
          : `saved-badge${reduction < 0 ? " negative" : ""}`,
        reduction === null ? "N/A" : `${formatNumber(reduction, 1)}%`
      ));
      row.appendChild(savedCell);

      const totalCell = element("td");
      appendMetricPair(totalCell, item, "normal_total", "diet_total", "");
      row.appendChild(totalCell);

      const latencyCell = element("td");
      appendMetricPair(latencyCell, item, "normal_latency", "diet_latency", "s");
      const delta = latencyDelta(item.normal_latency, item.diet_latency);
      latencyCell.appendChild(element(
        "span",
        `latency-delta ${delta.className}`.trim(),
        delta.text
      ));
      row.appendChild(latencyCell);
      benchmarkCaseRows.appendChild(row);
    });
  }

  const initialSummaryNode = document.getElementById("benchmark-insights-summary");
  const initialSummary = initialSummaryNode
    ? JSON.parse(initialSummaryNode.textContent || "{}")
    : {};
  renderInsightsSummary(initialSummary);
  renderCaseBreakdown(chartData(), initialCaseQuestions);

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

  function setBenchmarkError(message) {
    setBenchmarkLoading(false);
    benchmarkEmpty.hidden = true;
    setTextContent(benchmarkErrorMessage, message);
    benchmarkError.hidden = false;
  }

  function renderBenchmarkRun(payload) {
    if (!payload.run || payload.run.status !== "completed" || !Array.isArray(payload.charts)) {
      throw new Error("The selected benchmark run is unavailable or incomplete.");
    }
    renderInsightsSummary(payload.insights || {});
    renderCaseBreakdown(payload.charts, payload.case_questions);
    benchmarkInsightsContent.hidden = false;
    setTextContent(
      benchmarkRunLabel,
      `Run #${payload.run.id} · ${new Date(payload.run.created_at).toLocaleString()}`
    );
    benchmarkEmpty.hidden = true;
    benchmarkError.hidden = true;
  }

  async function loadBenchmarkRun(runId) {
    setBenchmarkLoading(true);
    setTextContent(benchmarkLoading, "Loading benchmark insights…");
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
    renderInsightsSummary({});
    renderCaseBreakdown([], initialCaseQuestions);
    benchmarkInsightsContent.hidden = true;
    setTextContent(benchmarkRunLabel, "No completed benchmark runs");
    setBenchmarkLoading(false);
    benchmarkError.hidden = true;
    setTextContent(
      benchmarkEmpty,
      incompleteRuns
        ? "No benchmark results available. Finish the incomplete benchmark run to view insights."
        : "No benchmark results available. Run a benchmark to view insights."
    );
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
    setTextContent(benchmarkLoading, "Loading benchmark insights…");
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
  document.getElementById("benchmark-retry").addEventListener("click", refreshBenchmarkRuns);
  refreshBenchmarkRuns();
  window.setInterval(refreshBenchmarkRuns, 30000);
  loadHistory();
})();
