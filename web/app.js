const state = {
  registry: { models: [] },
  settings: {},
  files: { input: [], outputs: [] },
  presets: [],
  workflows: [],
  records: [],
  selectedJob: null,
  pollTimer: null,
  selectedManagedModelId: null,
  selectedCategory: "All",
  compareRecords: [],
};

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    throw new Error(await response.text());
  }
  return response.json();
}

async function boot() {
  bindTabs();
  bindActions();
  await loadSettings();
  await loadModels();
  await loadPresets();
  await loadWorkflows();
  await loadFiles();
  await loadRecords();
  $("apiDot").classList.add("ready");
  $("apiStatus").textContent = "Local UI ready";
}

function bindTabs() {
  document.querySelectorAll(".tab").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((tab) => tab.classList.remove("active"));
      document.querySelectorAll(".view").forEach((view) => view.classList.remove("active"));
      button.classList.add("active");
      $(`${button.dataset.view}View`).classList.add("active");
    });
  });
}

function bindActions() {
  $("modelSelect").addEventListener("change", renderParameters);
  $("runButton").addEventListener("click", createJob);
  $("refreshFiles").addEventListener("click", loadFiles);
  $("refreshHistory").addEventListener("click", loadFiles);
  $("saveModels").addEventListener("click", saveModels);
  $("uploadInput").addEventListener("change", uploadFiles);
  $("saveSettings").addEventListener("click", saveSettings);
  $("verifyApi").addEventListener("click", verifyApi);
  $("addModel").addEventListener("click", addModel);
  $("saveModelForm").addEventListener("click", saveModelForm);
  $("deleteModel").addEventListener("click", deleteModel);
  $("addParameter").addEventListener("click", addParameter);
  $("verifyModel").addEventListener("click", verifyCurrentModel);
  $("savePreset").addEventListener("click", savePreset);
  $("applyPreset").addEventListener("click", applyPreset);
  $("deletePreset").addEventListener("click", deletePreset);
  $("saveWorkflow").addEventListener("click", saveWorkflow);
  $("applyWorkflow").addEventListener("click", applyWorkflow);
  $("runWorkflow").addEventListener("click", runWorkflow);
  $("deleteWorkflow").addEventListener("click", deleteWorkflow);
  $("workflowSelect").addEventListener("change", renderWorkflowEditor);
  $("clearCompare").addEventListener("click", () => {
    state.compareRecords = [];
    renderCompare();
  });
}

async function loadSettings() {
  state.settings = await api("/api/settings");
  $("providerInput").value = state.settings.provider || "";
  $("baseUrlInput").value = state.settings.base_url || "";
  $("apiKeyInput").value = "";
  $("timeoutInput").value = state.settings.timeout_seconds || 120;
  $("settingsHint").textContent = state.settings.has_api_key ? "已保存 API Key" : "未保存 API Key";
}

async function loadModels() {
  state.registry = await api("/api/models");
  $("modelsEditor").value = JSON.stringify(state.registry, null, 2);
  const select = $("modelSelect");
  select.innerHTML = "";
  for (const model of state.registry.models) {
    const option = document.createElement("option");
    option.value = model.id;
    option.textContent = `${model.name} · ${model.capability}`;
    select.appendChild(option);
  }
  if (!state.selectedManagedModelId && state.registry.models[0]) {
    state.selectedManagedModelId = state.registry.models[0].id;
  }
  renderParameters();
  renderModelManager();
}

async function saveModels() {
  const registry = JSON.parse($("modelsEditor").value);
  await api("/api/models", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(registry),
  });
  await loadModels();
}

async function saveSettings() {
  const saved = await api("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider: $("providerInput").value,
      base_url: $("baseUrlInput").value,
      api_key: $("apiKeyInput").value,
      timeout_seconds: Number($("timeoutInput").value || 120),
    }),
  });
  state.settings = saved;
  $("apiKeyInput").value = "";
  $("settingsHint").textContent = saved.has_api_key ? "已保存 API Key" : "未保存 API Key";
}

async function verifyApi() {
  $("verifyResult").textContent = "验证中...";
  const result = await api("/api/verify", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  $("verifyResult").textContent = JSON.stringify(result, null, 2);
}

async function loadFiles() {
  state.files = await api("/api/files");
  renderInputImages();
  renderHistory();
}

async function loadPresets() {
  const payload = await api("/api/presets");
  state.presets = payload.presets || [];
  renderPresets();
}

async function loadWorkflows() {
  const payload = await api("/api/workflows");
  state.workflows = payload.workflows || [];
  renderWorkflows();
}

async function loadRecords() {
  const payload = await api("/api/records");
  state.records = payload.records || [];
  renderRecords();
}

async function uploadFiles(event) {
  const form = new FormData();
  for (const file of event.target.files) {
    form.append("files", file);
  }
  await fetch("/api/upload", { method: "POST", body: form });
  event.target.value = "";
  await loadFiles();
}

function selectedModel() {
  return state.registry.models.find((model) => model.id === $("modelSelect").value);
}

function renderParameters() {
  const model = selectedModel();
  $("capabilityBadge").textContent = model ? model.capability : "-";
  const container = $("paramFields");
  container.innerHTML = "";
  if (!model) return;
  for (const param of model.parameters || []) {
    const label = document.createElement("label");
    label.className = `field ${param.type === "text" ? "full" : ""}`;
    const span = document.createElement("span");
    span.textContent = param.label || param.name;
    label.appendChild(span);

    let input;
    if (param.type === "select") {
      input = document.createElement("select");
      for (const value of param.options || []) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = value || "default";
        input.appendChild(option);
      }
    } else if (param.type === "text") {
      input = document.createElement("textarea");
      input.rows = 2;
    } else {
      input = document.createElement("input");
      input.type = param.type === "integer" || param.type === "number" ? "number" : "text";
      if (param.min !== undefined) input.min = param.min;
      if (param.max !== undefined) input.max = param.max;
      if (param.step !== undefined) input.step = param.step;
    }
    input.dataset.param = param.name;
    input.value = param.default ?? "";
    label.appendChild(input);
    container.appendChild(label);
  }
}

function renderPresets() {
  const select = $("presetSelect");
  select.innerHTML = "";
  const empty = document.createElement("option");
  empty.value = "";
  empty.textContent = "选择预设";
  select.appendChild(empty);
  for (const preset of state.presets) {
    const option = document.createElement("option");
    option.value = preset.id;
    option.textContent = `${preset.name} · ${preset.model_id}`;
    select.appendChild(option);
  }
}

async function savePreset() {
  const model = selectedModel();
  const name = $("presetNameInput").value.trim() || `${model.name} preset`;
  const saved = await api("/api/presets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      model_id: model.id,
      prompt: $("promptInput").value,
      params: collectParams(),
      inputs: collectInputs(),
      image_urls: collectImageUrls(),
    }),
  });
  $("presetNameInput").value = saved.name;
  await loadPresets();
  $("presetSelect").value = saved.id;
}

function currentPreset() {
  return state.presets.find((preset) => preset.id === $("presetSelect").value);
}

function applyPreset() {
  const preset = currentPreset();
  if (!preset) return;
  $("modelSelect").value = preset.model_id;
  renderParameters();
  $("promptInput").value = preset.prompt || "";
  for (const [name, value] of Object.entries(preset.params || {})) {
    const input = [...document.querySelectorAll("[data-param]")].find((item) => item.dataset.param === name);
    if (input) input.value = value;
  }
  $("imageUrlInput").value = (preset.image_urls || []).join(", ");
  document.querySelectorAll("#inputImages input").forEach((input) => {
    input.checked = (preset.inputs || []).includes(input.value);
  });
}

async function deletePreset() {
  const preset = currentPreset();
  if (!preset) return;
  await fetch(`/api/presets/${encodeURIComponent(preset.id)}`, { method: "DELETE" });
  await loadPresets();
}

function renderWorkflows() {
  const select = $("workflowSelect");
  select.innerHTML = "";
  const empty = document.createElement("option");
  empty.value = "";
  empty.textContent = "选择工作流";
  select.appendChild(empty);
  for (const workflow of state.workflows) {
    const option = document.createElement("option");
    option.value = workflow.id;
    option.textContent = `${workflow.name || workflow.id} · ${workflow.adapter || "openai-compatible"}`;
    select.appendChild(option);
  }
  renderWorkflowEditor();
}

function currentWorkflow() {
  return state.workflows.find((workflow) => workflow.id === $("workflowSelect").value);
}

function workflowFromCurrentForm() {
  const model = selectedModel();
  const name = $("workflowNameInput").value.trim() || `${model.name} workflow`;
  return {
    name,
    adapter: "openai-compatible",
    description: "Created from the current workbench settings.",
    steps: [
      {
        model_id: model.id,
        prompt: $("promptInput").value,
        params: collectParams(),
        use_previous_media: true,
      },
    ],
  };
}

function renderWorkflowEditor() {
  const workflow = currentWorkflow();
  if (workflow) {
    $("workflowNameInput").value = workflow.name || "";
    $("workflowEditor").value = JSON.stringify(workflow, null, 2);
  } else {
    $("workflowEditor").value = JSON.stringify(workflowFromCurrentForm(), null, 2);
  }
}

async function saveWorkflow() {
  const workflow = JSON.parse($("workflowEditor").value || "{}");
  workflow.name = $("workflowNameInput").value.trim() || workflow.name || "Untitled workflow";
  const saved = await api("/api/workflows", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(workflow),
  });
  await loadWorkflows();
  $("workflowSelect").value = saved.id;
  renderWorkflowEditor();
}

function applyWorkflow() {
  const workflow = currentWorkflow();
  const step = workflow?.steps?.[0];
  if (!step) return;
  $("modelSelect").value = step.model_id;
  renderParameters();
  $("promptInput").value = step.prompt || "";
  for (const [name, value] of Object.entries(step.params || {})) {
    const input = [...document.querySelectorAll("[data-param]")].find((item) => item.dataset.param === name);
    if (input) input.value = value;
  }
}

async function runWorkflow() {
  const workflow = currentWorkflow();
  if (!workflow) return;
  $("runButton").disabled = true;
  $("runWorkflow").disabled = true;
  $("jobSummary").textContent = "工作流已提交";
  $("resultArea").className = "result-area empty";
  $("resultArea").textContent = "等待工作流结果...";
  $("progressWrap").classList.remove("hidden");
  setProgress(0, "queued", "0s");
  try {
    const created = await api(`/api/workflows/${encodeURIComponent(workflow.id)}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt: $("promptInput").value,
        inputs: collectInputs(),
        image_urls: collectImageUrls(),
      }),
    });
    state.selectedJob = created.job_id;
    pollJob(created.job_id);
  } catch (error) {
    showError(error);
    $("runButton").disabled = false;
    $("runWorkflow").disabled = false;
  }
}

async function deleteWorkflow() {
  const workflow = currentWorkflow();
  if (!workflow) return;
  await fetch(`/api/workflows/${encodeURIComponent(workflow.id)}`, { method: "DELETE" });
  await loadWorkflows();
}

function categories() {
  return ["All", ...new Set(state.registry.models.map((model) => model.category || "Other"))];
}

function renderModelManager() {
  renderCategoryFilters();
  renderModelCards();
  renderModelForm();
}

function renderCategoryFilters() {
  const wrap = $("categoryFilters");
  wrap.innerHTML = "";
  for (const category of categories()) {
    const button = document.createElement("button");
    button.className = `chip ${state.selectedCategory === category ? "active" : ""}`;
    button.textContent = category;
    button.addEventListener("click", () => {
      state.selectedCategory = category;
      renderModelManager();
    });
    wrap.appendChild(button);
  }
}

function visibleModels() {
  if (state.selectedCategory === "All") return state.registry.models;
  return state.registry.models.filter((model) => (model.category || "Other") === state.selectedCategory);
}

function renderModelCards() {
  const wrap = $("modelCards");
  wrap.innerHTML = "";
  for (const model of visibleModels()) {
    const button = document.createElement("button");
    button.className = `model-card ${model.id === state.selectedManagedModelId ? "active" : ""}`;
    button.innerHTML = `
      <strong>${escapeHtml(model.name || model.id)}</strong>
      <span>${escapeHtml(model.provider || "Default")} · ${escapeHtml(model.category || "Other")} · ${escapeHtml(model.capability || "-")}</span>
      <small>${escapeHtml(model.task?.model || "")}</small>
    `;
    button.addEventListener("click", () => {
      state.selectedManagedModelId = model.id;
      renderModelManager();
    });
    wrap.appendChild(button);
  }
}

function managedModel() {
  return state.registry.models.find((model) => model.id === state.selectedManagedModelId) || state.registry.models[0];
}

function renderModelForm() {
  const model = managedModel();
  if (!model) return;
  state.selectedManagedModelId = model.id;
  $("modelIdInput").value = model.id || "";
  $("modelNameInput").value = model.name || "";
  $("modelProviderInput").value = model.provider || "";
  $("modelCategoryInput").value = model.category || "";
  $("modelCapabilityInput").value = model.capability || "text";
  $("modelEndpointInput").value = model.task?.endpoint || "";
  $("modelNameApiInput").value = model.task?.model || "";
  $("modelDescriptionInput").value = model.description || "";
  $("modelPayloadInput").value = JSON.stringify(model.task?.payload || {}, null, 2);
  renderParameterEditor(model.parameters || []);
}

function renderParameterEditor(parameters) {
  const wrap = $("parameterEditor");
  wrap.innerHTML = "";
  parameters.forEach((param, index) => {
    const row = document.createElement("div");
    row.className = "parameter-row";
    row.innerHTML = `
      <input data-pindex="${index}" data-pfield="name" placeholder="name" value="${escapeAttr(param.name || "")}" />
      <input data-pindex="${index}" data-pfield="label" placeholder="label" value="${escapeAttr(param.label || "")}" />
      <select data-pindex="${index}" data-pfield="type">
        ${["string", "text", "integer", "number", "boolean", "select", "array"].map((type) => `<option value="${type}" ${param.type === type ? "selected" : ""}>${type}</option>`).join("")}
      </select>
      <select data-pindex="${index}" data-pfield="target">
        ${["payload", "extra_body"].map((target) => `<option value="${target}" ${param.target === target ? "selected" : ""}>${target}</option>`).join("")}
      </select>
      <input data-pindex="${index}" data-pfield="default" placeholder="default" value="${escapeAttr(param.default ?? "")}" />
      <input data-pindex="${index}" data-pfield="options" placeholder="options: a,b,c" value="${escapeAttr((param.options || []).join(","))}" />
      <button class="ghost small danger-text" data-remove-param="${index}">删除</button>
    `;
    wrap.appendChild(row);
  });
  wrap.querySelectorAll("[data-remove-param]").forEach((button) => {
    button.addEventListener("click", () => {
      const model = managedModel();
      model.parameters.splice(Number(button.dataset.removeParam), 1);
      renderModelForm();
    });
  });
}

function collectParameterEditor() {
  const params = [];
  document.querySelectorAll(".parameter-row").forEach((row) => {
    const item = {};
    row.querySelectorAll("[data-pfield]").forEach((input) => {
      item[input.dataset.pfield] = input.value;
    });
    if (item.name) {
      if (item.options) item.options = item.options.split(",").map((value) => value.trim()).filter(Boolean);
      else delete item.options;
      params.push(item);
    }
  });
  return params;
}

function addParameter() {
  const model = managedModel();
  model.parameters = collectParameterEditor();
  model.parameters.push({ name: "param_name", label: "Param", type: "string", target: "payload", default: "" });
  renderModelForm();
}

function addModel() {
  const id = `model-${Date.now()}`;
  const model = {
    id,
    name: "New Model",
    provider: $("providerInput").value || "Default",
    category: "Other",
    capability: "text",
    description: "",
    task: { endpoint: "/chat/completions", model: "model-name", payload: {} },
    parameters: [],
  };
  state.registry.models.push(model);
  state.selectedManagedModelId = id;
  state.selectedCategory = "All";
  renderModelManager();
}

async function saveModelForm() {
  const oldId = state.selectedManagedModelId;
  const model = managedModel();
  model.id = $("modelIdInput").value.trim();
  model.name = $("modelNameInput").value.trim();
  model.provider = $("modelProviderInput").value.trim() || "Default";
  model.category = $("modelCategoryInput").value.trim() || "Other";
  model.capability = $("modelCapabilityInput").value;
  model.description = $("modelDescriptionInput").value;
  model.task = model.task || {};
  model.task.endpoint = $("modelEndpointInput").value.trim();
  model.task.model = $("modelNameApiInput").value.trim();
  model.task.payload = JSON.parse($("modelPayloadInput").value || "{}");
  model.parameters = collectParameterEditor();
  state.selectedManagedModelId = model.id || oldId;
  $("modelsEditor").value = JSON.stringify(state.registry, null, 2);
  await saveModels();
}

async function deleteModel() {
  const model = managedModel();
  if (!model) return;
  state.registry.models = state.registry.models.filter((item) => item.id !== model.id);
  state.selectedManagedModelId = state.registry.models[0]?.id || null;
  $("modelsEditor").value = JSON.stringify(state.registry, null, 2);
  await saveModels();
}

async function verifyCurrentModel() {
  const model = managedModel();
  $("verifyResult").textContent = JSON.stringify({
    ok: Boolean(model?.task?.endpoint && model?.task?.model),
    model: model?.id,
    endpoint: model?.task?.endpoint,
    capability: model?.capability,
    note: "当前模型表单结构已验证；API 连通性请使用一键验证 API。",
  }, null, 2);
}

function renderInputImages() {
  const grid = $("inputImages");
  grid.innerHTML = "";
  for (const file of state.files.input) {
    const card = document.createElement("div");
    card.className = "image-card";
    card.innerHTML = `
      <img src="/media/input/${encodeURIComponent(file.name)}" alt="${escapeHtml(file.name)}" />
      <label><input type="checkbox" value="${escapeHtml(file.name)}" /> ${escapeHtml(file.name)}</label>
      <button class="asset-delete" data-delete-input="${escapeAttr(file.name)}">删除</button>
    `;
    grid.appendChild(card);
  }
  grid.querySelectorAll("[data-delete-input]").forEach((button) => {
    button.addEventListener("click", async () => {
      await fetch(`/api/files/input/${encodeURIComponent(button.dataset.deleteInput)}`, { method: "DELETE" });
      await loadFiles();
    });
  });
}

function collectParams() {
  const params = {};
  document.querySelectorAll("[data-param]").forEach((input) => {
    params[input.dataset.param] = input.value;
  });
  return params;
}

function collectInputs() {
  return [...document.querySelectorAll("#inputImages input:checked")].map((input) => input.value);
}

function collectImageUrls() {
  return $("imageUrlInput").value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

async function createJob() {
  const model = selectedModel();
  if (!model) return;
  $("runButton").disabled = true;
  $("jobSummary").textContent = "任务已提交";
  $("resultArea").className = "result-area empty";
  $("resultArea").textContent = "等待结果...";
  $("progressWrap").classList.remove("hidden");
  setProgress(0, "queued", "0s");
  try {
    const batchCount = Math.max(1, Math.min(20, Number($("batchCountInput").value || 1)));
    const request = {
      model_id: model.id,
      prompt: $("promptInput").value,
      params: collectParams(),
      inputs: collectInputs(),
      image_urls: collectImageUrls(),
    };
    const createdJobs = [];
    for (let index = 0; index < batchCount; index += 1) {
      const created = await api("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
      });
      createdJobs.push(created.job_id);
    }
    state.selectedJob = createdJobs[createdJobs.length - 1];
    $("jobSummary").textContent = batchCount === 1 ? `任务已提交 ${state.selectedJob}` : `已提交 ${batchCount} 个批量任务`;
    for (const jobId of createdJobs) pollJob(jobId);
  } catch (error) {
    showError(error);
    $("runButton").disabled = false;
  }
}

function pollJob(jobId) {
  const timer = setInterval(async () => {
    const job = await api(`/api/jobs/${jobId}`);
    renderJob(job);
    if (["completed", "failed", "timeout"].includes(job.status)) {
      clearInterval(timer);
      $("runButton").disabled = false;
      $("runWorkflow").disabled = false;
      await loadFiles();
      await loadRecords();
    }
  }, 1000);
  state.pollTimer = timer;
}

function renderJob(job) {
  $("rawJob").textContent = JSON.stringify(job, null, 2);
  $("jobSummary").textContent = `${job.status} · ${job.id}`;
  if (job.progress) {
    const percent = job.progress.progress ?? 0;
    setProgress(percent, job.progress.message || job.progress.status || job.status, `${job.progress.waited || 0}s`);
  } else {
    setProgress(job.status === "completed" ? 100 : 0, job.status, "");
  }
  if (job.error) showError(job.error);
  if (job.result) renderResult(job.result);
}

function setProgress(percent, text, waited) {
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  $("progressBar").style.width = `${value}%`;
  $("progressText").textContent = text;
  $("waitedText").textContent = waited;
}

function renderResult(result) {
  const area = $("resultArea");
  area.className = "result-area";
  area.innerHTML = "";
  if (result.text) {
    const pre = document.createElement("pre");
    pre.textContent = result.text;
    area.appendChild(pre);
  }
  for (const file of result.media || []) {
    const name = file.split("/").pop();
    const element = name.endsWith(".mp4") ? document.createElement("video") : document.createElement("img");
    element.src = `/media/outputs/${encodeURIComponent(name)}`;
    if (element.tagName === "VIDEO") element.controls = true;
    area.appendChild(element);
  }
  for (const file of result.files || []) {
    const name = file.split("/").pop();
    const link = document.createElement("a");
    link.href = `/media/outputs/${encodeURIComponent(name)}`;
    link.textContent = name;
    link.target = "_blank";
    area.appendChild(link);
    area.appendChild(document.createElement("br"));
  }
}

function showError(error) {
  const area = $("resultArea");
  area.className = "result-area";
  area.innerHTML = `<pre>${escapeHtml(String(error))}</pre>`;
}

function renderHistory() {
  const grid = $("historyGrid");
  grid.innerHTML = "";
  for (const file of state.files.outputs) {
    const card = document.createElement("article");
    card.className = "history-card";
    const url = `/media/outputs/${encodeURIComponent(file.name)}`;
    if (/\.(png|jpe?g|webp|gif)$/i.test(file.name)) {
      card.innerHTML = `<img src="${url}" alt="${escapeHtml(file.name)}" />`;
    } else if (/\.mp4$/i.test(file.name)) {
      card.innerHTML = `<video src="${url}" controls></video>`;
    }
    card.innerHTML += `<a href="${url}" target="_blank">${escapeHtml(file.name)}</a><small>${Math.round(file.size / 1024)} KB</small>`;
    card.innerHTML += `<button class="ghost small danger-text file-delete" data-delete-output="${escapeAttr(file.name)}">删除文件</button>`;
    grid.appendChild(card);
  }
  grid.querySelectorAll("[data-delete-output]").forEach((button) => {
    button.addEventListener("click", async () => {
      await fetch(`/api/files/output/${encodeURIComponent(button.dataset.deleteOutput)}`, { method: "DELETE" });
      await loadFiles();
    });
  });
}

function renderRecords() {
  const list = $("recordList");
  list.innerHTML = "";
  for (const record of state.records) {
    const button = document.createElement("button");
    button.className = "record-card";
    button.innerHTML = `
      <strong>${escapeHtml(record.model_name || record.model_id)}</strong>
      <span>${escapeHtml(record.capability || "")} · ${new Date((record.created_at || 0) * 1000).toLocaleString()}</span>
      <small>${escapeHtml(record.prompt || "")}</small>
    `;
    button.addEventListener("click", () => renderRecordDetail(record));
    list.appendChild(button);
  }
}

function renderRecordDetail(record) {
  const detail = $("recordDetail");
  detail.className = "record-detail";
  detail.innerHTML = `
    <button id="addToCompare" class="ghost small">加入对比</button>
    <dl>
      <dt>模型</dt><dd>${escapeHtml(record.model_name || record.model_id)}</dd>
      <dt>能力</dt><dd>${escapeHtml(record.capability || "")}</dd>
      <dt>Prompt</dt><dd>${escapeHtml(record.prompt || "")}</dd>
      <dt>输入图片</dt><dd>${escapeHtml((record.inputs || []).join(", ") || "-")}</dd>
    </dl>
    <h4>参数</h4>
    <pre>${escapeHtml(JSON.stringify(record.params || {}, null, 2))}</pre>
    <h4>结果</h4>
    <div class="record-media"></div>
    <h4>完整记录</h4>
    <pre>${escapeHtml(JSON.stringify(record, null, 2))}</pre>
  `;
  $("addToCompare").addEventListener("click", () => {
    if (!state.compareRecords.find((item) => item.id === record.id)) {
      state.compareRecords.push(record);
      renderCompare();
    }
  });
  const media = detail.querySelector(".record-media");
  for (const file of record.result?.media || []) {
    const name = file.split("/").pop();
    const element = name.endsWith(".mp4") ? document.createElement("video") : document.createElement("img");
    element.src = `/media/outputs/${encodeURIComponent(name)}`;
    if (element.tagName === "VIDEO") element.controls = true;
    media.appendChild(element);
  }
  for (const file of record.result?.files || []) {
    const name = file.split("/").pop();
    const link = document.createElement("a");
    link.href = `/media/outputs/${encodeURIComponent(name)}`;
    link.textContent = name;
    link.target = "_blank";
    media.appendChild(link);
    media.appendChild(document.createElement("br"));
  }
}

function renderCompare() {
  const grid = $("compareGrid");
  grid.innerHTML = "";
  for (const record of state.compareRecords) {
    const card = document.createElement("article");
    card.className = "compare-card";
    card.innerHTML = `
      <strong>${escapeHtml(record.model_name || record.model_id)}</strong>
      <small>${escapeHtml(record.prompt || "")}</small>
      <div class="compare-media"></div>
      <pre>${escapeHtml(JSON.stringify(record.params || {}, null, 2))}</pre>
    `;
    const media = card.querySelector(".compare-media");
    for (const file of record.result?.media || []) {
      const name = file.split("/").pop();
      const element = name.endsWith(".mp4") ? document.createElement("video") : document.createElement("img");
      element.src = `/media/outputs/${encodeURIComponent(name)}`;
      if (element.tagName === "VIDEO") element.controls = true;
      media.appendChild(element);
    }
    grid.appendChild(card);
  }
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function escapeAttr(value) {
  return escapeHtml(value).replaceAll("'", "&#39;");
}

boot().catch(showError);
