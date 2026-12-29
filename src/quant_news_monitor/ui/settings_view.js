let analysisCredentialPending = false;
let analysisCredentialDirty = false;
const analysisField = name => document.getElementById("analysis-" + name);

function selectedModelSettings() {
  return {provider: analysisField("provider").value, model: analysisField("model").value.trim(), base_url: analysisField("url").value.trim()};
}

function renderAnalysisCredential(status) {
  const select = analysisField("provider");
  if (!select || !status?.providers) return;
  if (!select.options.length) {
    for (const [id, preset] of Object.entries(status.providers)) select.add(new Option(preset.label, id));
  }
  if (!analysisCredentialDirty) {
    select.value = status.provider;
    analysisField("model").value = status.model;
    analysisField("url").value = status.base_url;
  }
  const selected = selectedModelSettings();
  const sameEndpoint = selected.provider === status.provider && selected.base_url === status.base_url;
  const sameModel = sameEndpoint && selected.model === status.model;
  const environment = sameEndpoint && status.source === "environment";
  analysisField("url-row").hidden = Boolean(status.providers[selected.provider]?.base_url);
  analysisField("key-status").textContent = !sameEndpoint ? "保存后使用所选服务商的密钥" : status.error ||
    (environment ? "使用环境变量 · 在启动环境中管理" : status.configured ? "密钥已保存 · 尚不代表连接成功" : "尚未配置");
  for (const field of ["provider", "model", "url"]) analysisField(field).disabled = analysisCredentialPending;
  analysisField("key-input").disabled = analysisCredentialPending || environment;
  analysisField("key-save").disabled = analysisCredentialPending || (sameModel && environment);
  analysisField("key-clear").disabled = analysisCredentialPending || !sameModel || !["windows_dpapi", "account"].includes(status.source);
  analysisField("key-test").disabled = analysisCredentialPending || !sameModel || !status.configured || Boolean(analysisField("key-input").value);
}

function editAnalysisCredential(field) {
  const status = state.dashboard?.settings?.api_credential;
  if (!status?.providers) return;
  analysisCredentialDirty = true;
  if (field === "provider") {
    const preset = analysisField("provider").value === status.provider ? status : status.providers[analysisField("provider").value];
    analysisField("model").value = preset.model;
    analysisField("url").value = preset.base_url;
  }
  if (field === "provider" || field === "url") analysisField("key-input").value = "";
  renderAnalysisCredential(status);
}

async function saveAnalysisCredential(clear = false, refresh = true) {
  if (analysisCredentialPending) return;
  const input = analysisField("key-input"), apiKey = input.value.trim();
  const body = selectedModelSettings();
  if (!body.model || !body.base_url) { showToast("请填写模型 ID 和 API 地址", "error"); return; }
  if (clear) body.clear = true;
  else if (apiKey) body.api_key = apiKey;
  input.value = "";
  analysisCredentialPending = true;
  renderAnalysisCredential(state.dashboard?.settings?.api_credential);
  try {
    const status = await api("/api/analysis/credential", {method: "POST", body});
    state.dashboard.settings.api_credential = status;
    analysisCredentialDirty = false;
    if (refresh) {
      showToast(clear ? "当前服务商的密钥已清除" : "模型设置已保存", "success");
      await refreshDashboard({silent:true});
    }
    return true;
  } catch (error) {
    showToast(error.message || "模型设置保存失败", "error");
  } finally {
    analysisCredentialPending = false;
    renderAnalysisCredential(state.dashboard?.settings?.api_credential);
  }
}

async function testAnalysisConnection() {
  if (analysisCredentialPending) return;
  analysisCredentialPending = true;
  const button = analysisField("key-test");
  button.textContent = "测试中…";
  renderAnalysisCredential(state.dashboard?.settings?.api_credential);
  try {
    await api("/api/analysis/test", {method: "POST", body: selectedModelSettings()});
    showToast("连接成功，所选模型已返回有效结果", "success");
  } catch (error) {
    showToast(error.message || "连接测试失败", "error");
  } finally {
    button.textContent = "测试连接";
    analysisCredentialPending = false;
    renderAnalysisCredential(state.dashboard?.settings?.api_credential);
  }
}

async function saveXToken() {
  const input = document.getElementById("x-token-input");
  const token = input.value.trim();
  if (!token) {
    showToast("请输入 X API Bearer Token", "error");
    return;
  }
  const button = document.getElementById("x-token-save-button");
  button.disabled = true;
  try {
    await api("/api/trump/token", { method: "POST", body: { token } });
    input.value = "";
    showToast("Token 已加密保存，正在验证连接", "success");
    pollTrumpStatus();
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function clearXToken() {
  if (!window.confirm("清除本机保存的 X API Token？")) return;
  try {
    await api("/api/trump/token", { method: "POST", body: { clear: true } });
    document.getElementById("x-token-input").value = "";
    showToast("X API Token 已清除", "success");
    await refreshDashboard({ silent: true });
  } catch (error) {
    showToast(error.message, "error");
  }
}

function renderSettings(data) {
  const settings = data.settings;
  if (!state.settingsDirty) {
  document.getElementById("setting-interval").value = settings.poll_interval_seconds || settings.poll_interval_minutes * 60;
  document.getElementById("setting-lookback").value = settings.lookback_hours;
  document.getElementById("setting-candidates").value = settings.max_items_per_asset;
  document.getElementById("setting-asset-news-interval").value = settings.asset_news_interval_seconds;
  document.getElementById("setting-threshold").value = settings.alert_threshold;
  document.getElementById("threshold-output").value = Number(settings.alert_threshold).toFixed(2);
  document.getElementById("setting-rss").checked = settings.google_news_rss;
  document.getElementById("setting-yahoo-rss").checked = settings.yahoo_finance_rss;
  document.getElementById("setting-bing-rss").checked = settings.bing_news_rss;
  document.getElementById("setting-translation").checked = settings.news_translation_enabled;
  document.getElementById("setting-fundamentals").checked = settings.fundamentals_enabled;
  document.getElementById("setting-movement-scope").value = settings.movement_scope || "portfolio";
  state.analysisMode = settings.analysis_mode;
  document.querySelectorAll("#analysis-mode-control button").forEach((button) => {
    button.classList.toggle("active", button.dataset.value === state.analysisMode);
  });
  }
  const engine = settings.api_key_configured ? `${settings.model} 凭据已配置，实际引擎以分析记录为准` : "未配置远程模型，本地规则可用。";
  document.getElementById("model-status").textContent = "监测与研究配置";
  document.getElementById("model-status").title = engine;
  document.getElementById("analysis-engine-caption").textContent = settings.api_key_configured ? "远程模型已配置" : "本地规则可用";
  document.getElementById("analysis-engine-caption").title = engine;
  const translation = data.translation || {};
  document.getElementById("translation-status").textContent = translation.error ? "部分译文待检查" : `待处理 ${translation.pending || 0} · 保留原文`;
  document.getElementById("translation-status").title = translation.error || `${translation.state || "等待"}；机器翻译不参与情绪计算`;
  const xRuntime = data.trump?.runtime || {};
  document.getElementById("x-token-status").title = xRuntime.configured
    ? `${xRuntime.message || "已配置"}${xRuntime.credential_source === "environment" ? " · 环境变量" : " · Windows 加密存储"}`
    : "尚未配置 X API";
  document.getElementById("x-token-status").textContent = xRuntime.configured ? "接口已配置" : "未配置 · 不影响公开资讯";
  if (!state.settingsReady) {
    document.querySelectorAll("#settings-form input, #settings-form select, #analysis-mode-control button, #settings-save, #x-token-save-button, #x-token-clear-button, #analysis-key-save, #analysis-key-clear").forEach(control=>{control.disabled=false;});
    state.settingsReady=true;
  }
  renderAnalysisCredential(settings.api_credential);
}

async function refreshFeatureHealth() {
  const status = document.getElementById("feature-health-status");
  try {
    const result = await api("/api/features");
    renderFeatureHealth(result);
  } catch (error) {
    if (error?.stale) {
      window.setTimeout(() => { if (state.currentView === "settings") refreshFeatureHealth(); }, 600);
      return;
    }
    status.textContent = `状态读取失败：${error.message}`;
  }
}

function renderFeatureHealth(result) {
  const labels = {disabled:"已关闭",blocked:"待配置",empty:"待录入",error:"需检查",waiting:"待更新"};
  const names = {earnings:"财报预告",news:"新闻与事件",translation:"中文翻译",fundamentals:"公司财报",movements:"市场异动",portfolio:"持仓行情",social:"公开社交",trump:"Trump 政策",model:"远程新闻模型",forward:"前向记录",notifications:"系统提醒"};
  const container = document.getElementById("feature-health");
  const visibleFeatures = result.features.filter(feature => !["running","ready"].includes(feature.state));
  const signature = JSON.stringify(visibleFeatures);
  document.getElementById("feature-health-status").textContent = `检查于 ${formatDate(result.checked_at, true)} · ${visibleFeatures.length ? `${visibleFeatures.length} 项状态提醒` : "暂无待处理状态"}`;
  if (container.dataset.signature === signature) return;
  const focusedId = container.contains(document.activeElement) ? document.activeElement.dataset.featureId : null;
  container.dataset.signature = signature;
  container.replaceChildren();
  for (const feature of visibleFeatures) {
    const label = labels[feature.state] || "待确认", row = el("button", "settings-health-row");
    row.type = "button"; row.dataset.featureId = feature.id; row.dataset.state = feature.state;
    row.title = `${feature.name}：${label}；查看详情`;
    row.append(el("strong", "", names[feature.id] || feature.name), el("span", "", label), uiIcon("arrow-right"));
    row.addEventListener("click",()=>{
      document.getElementById("settings-feature-title").textContent = feature.name;
      document.getElementById("settings-feature-state").textContent = label;
      document.getElementById("settings-feature-detail").textContent = feature.detail;
      document.getElementById("settings-feature-dialog").showModal();
    });
    container.append(row);
    if (focusedId === feature.id) row.focus({preventScroll:true});
  }
  if (focusedId && !visibleFeatures.some(feature => feature.id === focusedId)) document.getElementById("settings-health-refresh").focus({preventScroll:true});
}

function renderManualWatchlist(data) {
  const select = document.getElementById("manual-watch-select");
  const previous = select.value;
  select.replaceChildren();
  (data.watchlist || []).forEach((item) => {
    const option = el("option", "", `${marketLabels[item.market] || item.market} · ${item.symbol} · ${item.name}`);
    option.value = `${item.market}:${item.symbol}`;
    select.append(option);
  });
  if (Array.from(select.options).some(option => option.value === previous)) select.value = previous;
  briefAfterTitle("manual-watch-select", select.value);
}

