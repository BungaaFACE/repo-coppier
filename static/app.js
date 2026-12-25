const state = {
  settings: null,
  scheduler: null,
  mappings: [],
  reposRenderKey: '',
  remoteRepos: { github: [], gitlab: [] },
};

const STATUS_LABELS = {
  LATEST: 'актуален',
  UPDATE: 'нужно обновить',
  CREATE: 'нужно создать',
  SKIP: 'пропущен',
  PENDING: 'не проверен',
  ERROR: 'ошибка',
};

const els = {
  modeBadge: document.getElementById('modeBadge'),
  lastRun: document.getElementById('lastRun'),
  nextRun: document.getElementById('nextRun'),
  actionMessage: document.getElementById('actionMessage'),
  syncBtn: document.getElementById('syncBtn'),
  statusBtn: document.getElementById('statusBtn'),
  settingsForm: document.getElementById('settingsForm'),
  intervalInput: document.getElementById('intervalInput'),
  autoSyncInput: document.getElementById('autoSyncInput'),
  forceInput: document.getElementById('forceInput'),
  githubTokenInput: document.getElementById('githubTokenInput'),
  gitlabTokenInput: document.getElementById('gitlabTokenInput'),
  githubTokenHint: document.getElementById('githubTokenHint'),
  gitlabTokenHint: document.getElementById('gitlabTokenHint'),
  reloadReposBtn: document.getElementById('reloadReposBtn'),
  addRepoForm: document.getElementById('addRepoForm'),
  addOriginInput: document.getElementById('addOriginInput'),
  addDestinationInput: document.getElementById('addDestinationInput'),
  repoSelectInput: document.getElementById('repoSelectInput'),
  repoNameInput: document.getElementById('repoNameInput'),
  reposBody: document.getElementById('reposBody'),
  originHint: document.getElementById('originHint'),
  logs: document.getElementById('logs'),
  lastError: document.getElementById('lastError'),
};

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function formatTime(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('ru-RU');
}

function setMessage(text, isError = false) {
  els.actionMessage.textContent = text || '';
  els.actionMessage.className = isError ? 'error' : 'muted';
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `Ошибка запроса ${response.status}`);
  }
  return data;
}

function fillSettings(settings) {
  els.intervalInput.value = settings.sync_interval_minutes;
  els.autoSyncInput.checked = Boolean(settings.auto_sync);
  els.forceInput.checked = Boolean(settings.force);
}

function fillTokens(tokens) {
  const github = tokens?.github || {};
  const gitlab = tokens?.gitlab || {};
  els.githubTokenHint.textContent = github.configured ? `текущий ключ: ${github.masked}` : 'ключ не задан';
  els.gitlabTokenHint.textContent = gitlab.configured ? `текущий ключ: ${gitlab.masked}` : 'ключ не задан';
}

function serviceLink(label, url) {
  const text = escapeHtml(label || '—');
  if (!url) return `<span class="service-name">${text}</span>`;
  return `<a class="repo-link service-name" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${text}</a>`;
}

function mappingKey(row) {
  return `${row.origin}::${row.destination}::${row.name}`;
}

function renderRepos() {
  const rows = state.scheduler?.repos || [];
  els.originHint.textContent = `Всего связок: ${rows.length}`;

  const renderKey = JSON.stringify(rows);
  if (renderKey === state.reposRenderKey) return;
  state.reposRenderKey = renderKey;

  if (!rows.length) {
    els.reposBody.innerHTML = '<tr><td colspan="5" class="muted">Репозитории ещё не добавлены</td></tr>';
    return;
  }

  els.reposBody.innerHTML = rows.map((row) => {
    const status = row.status || 'PENDING';
    const originCommit = row.origin_commit ? formatTime(row.origin_commit) : 'нет данных';
    const destinationCommit = row.destination_commit ? formatTime(row.destination_commit) : 'нет данных';
    const repoName = escapeHtml(row.name);
    const nameCell = row.origin_url
      ? `<a class="repo-link" href="${escapeHtml(row.origin_url)}" target="_blank" rel="noopener noreferrer">${repoName}</a>`
      : repoName;
    return `
      <tr>
        <td>${nameCell}</td>
        <td>
          ${serviceLink(row.origin, row.origin_url)}
          <span class="commit-meta">${originCommit}</span>
        </td>
        <td>
          ${serviceLink(row.destination, row.destination_url)}
          <span class="commit-meta">${destinationCommit}</span>
        </td>
        <td>
          <span class="badge ${status}">${STATUS_LABELS[status] || status}</span>
          ${row.error ? `<span class="commit-meta">${escapeHtml(row.error)}</span>` : ''}
        </td>
        <td>
          <div class="row-actions">
            <button class="btn" data-sync="${repoName}" data-origin="${escapeHtml(row.origin)}" data-destination="${escapeHtml(row.destination)}">Sync</button>
            <button class="btn danger" data-remove="${repoName}" data-origin="${escapeHtml(row.origin)}" data-destination="${escapeHtml(row.destination)}">Удалить</button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

function renderScheduler() {
  const scheduler = state.scheduler || {};
  const mode = scheduler.running ? scheduler.mode : 'idle';
  const labels = { idle: 'ожидание', sync: 'синхронизация', status: 'проверка' };
  els.modeBadge.className = `badge ${mode}`;
  els.modeBadge.textContent = labels[mode] || mode;
  els.lastRun.textContent = formatTime(scheduler.last_finished_at || scheduler.last_started_at);
  els.nextRun.textContent = state.settings?.auto_sync ? formatTime(scheduler.next_sync_at) : 'автосинхронизация выключена';
  els.syncBtn.disabled = Boolean(scheduler.running);
  els.statusBtn.disabled = Boolean(scheduler.running);
  els.lastError.textContent = scheduler.last_error || '';
  els.logs.textContent = (scheduler.logs || []).join('\n') || 'Пока нет записей';
  els.logs.scrollTop = els.logs.scrollHeight;
}

function fillRepoSelect(repos) {
  const current = els.repoSelectInput.value;
  if (!repos.length) {
    els.repoSelectInput.innerHTML = '<option value="">Список недоступен, укажите имя вручную</option>';
    return;
  }
  els.repoSelectInput.innerHTML = ['<option value="">Выберите репозиторий</option>']
    .concat(repos.map((name) => `<option value="${name}">${name}</option>`))
    .join('');
  if (repos.includes(current)) els.repoSelectInput.value = current;
}

async function loadRemoteRepos(service) {
  els.repoSelectInput.innerHTML = '<option value="">Загрузка списка...</option>';
  try {
    const data = await api(`/api/services/${service}/repos`);
    state.remoteRepos[service] = data.repos || [];
    fillRepoSelect(state.remoteRepos[service]);
  } catch (error) {
    fillRepoSelect([]);
    setMessage(`Не удалось загрузить репозитории ${service}: ${error.message}`, true);
  }
}

async function refreshState(fillForm = false) {
  const data = await api('/api/state');
  state.settings = data.settings;
  state.scheduler = data.scheduler;
  state.mappings = data.mappings || [];
  state.tokens = data.tokens || {};
  if (fillForm) {
    fillSettings(data.settings);
    fillTokens(data.tokens);
  }
  renderScheduler();
  renderRepos();
  if (fillForm) await loadRemoteRepos(els.addOriginInput.value);
}

els.settingsForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    const payload = {
      sync_interval_minutes: Number(els.intervalInput.value),
      auto_sync: els.autoSyncInput.checked,
      force: els.forceInput.checked,
    };
    state.settings = await api('/api/settings', { method: 'PUT', body: JSON.stringify(payload) });
    fillSettings(state.settings);
    const tokenPayload = {};
    if (els.githubTokenInput.value.trim()) tokenPayload.github = els.githubTokenInput.value.trim();
    if (els.gitlabTokenInput.value.trim()) tokenPayload.gitlab = els.gitlabTokenInput.value.trim();
    if (Object.keys(tokenPayload).length) {
      state.tokens = await api('/api/tokens', { method: 'PUT', body: JSON.stringify(tokenPayload) });
      els.githubTokenInput.value = '';
      els.gitlabTokenInput.value = '';
      fillTokens(state.tokens);
      await loadRemoteRepos(els.addOriginInput.value);
    }
    setMessage('Настройки сохранены и применены');
    await refreshState();
  } catch (error) {
    setMessage(error.message, true);
  }
});

els.addOriginInput.addEventListener('change', async () => {
  if (els.addOriginInput.value === els.addDestinationInput.value) {
    els.addDestinationInput.value = els.addOriginInput.value === 'github' ? 'gitlab' : 'github';
  }
  await loadRemoteRepos(els.addOriginInput.value);
});

els.addDestinationInput.addEventListener('change', () => {
  if (els.addOriginInput.value === els.addDestinationInput.value) {
    els.addOriginInput.value = els.addDestinationInput.value === 'github' ? 'gitlab' : 'github';
    loadRemoteRepos(els.addOriginInput.value);
  }
});

els.addRepoForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const name = els.repoNameInput.value.trim() || els.repoSelectInput.value;
  if (!name) {
    setMessage('Выберите репозиторий или укажите имя', true);
    return;
  }
  try {
    await api('/api/repos', {
      method: 'POST',
      body: JSON.stringify({
        origin: els.addOriginInput.value,
        destination: els.addDestinationInput.value,
        name,
      }),
    });
    els.repoNameInput.value = '';
    els.repoSelectInput.value = '';
    setMessage('Репозиторий добавлен');
    await refreshState();
  } catch (error) {
    setMessage(error.message, true);
  }
});

els.syncBtn.addEventListener('click', async () => {
  try {
    await api('/api/sync', { method: 'POST', body: '{}' });
    setMessage('Синхронизация запущена');
    await refreshState();
  } catch (error) {
    setMessage(error.message, true);
  }
});

els.reloadReposBtn.addEventListener('click', async () => {
  try {
    await api('/api/repos/reload', { method: 'POST', body: '{}' });
    state.reposRenderKey = '';
    setMessage('Файл репозиториев перечитан');
    await refreshState();
  } catch (error) {
    setMessage(error.message, true);
  }
});

els.statusBtn.addEventListener('click', async () => {
  try {
    await api('/api/status', { method: 'POST', body: '{}' });
    setMessage('Проверка статусов запущена');
    await refreshState();
  } catch (error) {
    setMessage(error.message, true);
  }
});

els.reposBody.addEventListener('click', async (event) => {
  const button = event.target.closest('button');
  if (!button) return;
  const syncName = button.getAttribute('data-sync');
  const removeName = button.getAttribute('data-remove');
  const origin = button.getAttribute('data-origin');
  const destination = button.getAttribute('data-destination');
  try {
    if (syncName) {
      await api('/api/sync', {
        method: 'POST',
        body: JSON.stringify({ name: syncName, origin, destination }),
      });
      setMessage(`Синхронизация ${syncName} запущена`);
      await refreshState();
    }
    if (removeName) {
      await api('/api/repos', {
        method: 'DELETE',
        body: JSON.stringify({ name: removeName, origin, destination }),
      });
      setMessage(`Репозиторий ${removeName} удалён`);
      await refreshState();
    }
  } catch (error) {
    setMessage(error.message, true);
  }
});

refreshState(true).catch((error) => setMessage(error.message, true));
setInterval(() => {
  refreshState().catch(() => {});
}, 2000);
