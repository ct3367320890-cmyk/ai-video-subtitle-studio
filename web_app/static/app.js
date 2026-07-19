const form = document.querySelector('#jobForm');
const formMessage = document.querySelector('#formMessage');
const jobsEl = document.querySelector('#jobs');
const dubToggle = document.querySelector('#dubToggle');
const dubFields = document.querySelector('#dubFields');
const apiKeyInput = form.querySelector('input[name="api_key"]');

const labels = {
  queued: '排队中',
  running: '处理中',
  completed: '完成',
  failed: '失败',
  paused: '已暂停',
  cancelled: '已暂停',
};

const downloadOrder = ['dubbed', 'burned', 'muxed', 'dubbed_audio', 'translated', 'translated_txt', 'source'];

function updateDubbingFields() {
  if (!dubToggle || !dubFields) return;
  dubFields.hidden = !dubToggle.checked;
}

if (dubToggle && dubFields) {
  dubToggle.addEventListener('change', updateDubbingFields);
}
updateDubbingFields();

if (apiKeyInput && window.apiKeyStorage) {
  apiKeyInput.value = window.apiKeyStorage.loadSavedApiKey(window.localStorage);
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  formMessage.textContent = '正在提交任务...';
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;

  try {
    const response = await fetch('/api/jobs', {
      method: 'POST',
      body: new FormData(form),
    });
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || '提交失败');
    }
    if (apiKeyInput && window.apiKeyStorage) {
      window.apiKeyStorage.saveApiKey(window.localStorage, apiKeyInput.value);
    }
    const createdCount = Array.isArray(payload) ? payload.length : 1;
    formMessage.textContent = createdCount > 1 ? `已创建 ${createdCount} 个任务，按队列依次处理。` : '任务已创建，处理中。';
    await loadJobs();
  } catch (error) {
    formMessage.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

async function loadJobs() {
  const response = await fetch('/api/jobs');
  const jobs = await response.json();
  renderJobs(jobs);
}

function renderJobs(jobs) {
  if (!jobs.length) {
    jobsEl.innerHTML = '<div class="empty">还没有任务</div>';
    return;
  }

  jobsEl.innerHTML = jobs.map(renderJob).join('');
}

jobsEl.addEventListener('click', async (event) => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const { action, jobId } = button.dataset;
  button.disabled = true;
  try {
    if (action === 'delete') {
      await fetch(`/api/jobs/${jobId}`, { method: 'DELETE' });
    }
    if (action === 'cancel') {
      await fetch(`/api/jobs/${jobId}/cancel`, { method: 'POST' });
    }
    if (action === 'pause') {
      await fetch(`/api/jobs/${jobId}/pause`, { method: 'POST' });
    }
    if (action === 'resume') {
      await fetch(`/api/jobs/${jobId}/resume`, { method: 'POST' });
    }
    await loadJobs();
  } catch (error) {
    button.disabled = false;
  }
});

function renderJob(job) {
  const status = labels[job.status] || job.status;
  const progress = Number.isFinite(Number(job.progress)) ? Number(job.progress) : 0;
  const safeProgress = Math.max(0, Math.min(100, progress));
  const outputs = job.outputs || {};
  const downloads = downloadOrder
    .filter((kind) => Object.prototype.hasOwnProperty.call(outputs, kind))
    .map((kind) => {
      const label = {
        source: '原文 SRT',
        translated: '中文字幕',
        translated_txt: '中文字幕 TXT',
        muxed: '下载中文字幕视频',
        burned: '下载硬字幕视频',
        dubbed_audio: 'AI 配音音轨',
        dubbed: job.burn ? '下载硬字幕配音视频' : '下载配音视频',
      }[kind] || kind;
      const primary = kind === 'muxed' || kind === 'burned' || kind === 'dubbed' ? ' primary-download' : '';
      return `<a class="download-link${primary}" href="/api/jobs/${job.id}/download?kind=${kind}" download>${label}</a>`;
    })
    .join('');
  const actionButtons = [
    job.status === 'queued'
      ? `<button class="job-action pause" type="button" data-action="pause" data-job-id="${escapeHtml(job.id)}">暂停</button>`
      : '',
    job.status === 'running'
      ? `<button class="job-action pause" type="button" data-action="cancel" data-job-id="${escapeHtml(job.id)}">停止</button>`
      : '',
    ['paused', 'cancelled', 'failed'].includes(job.status)
      ? `<button class="job-action pause" type="button" data-action="resume" data-job-id="${escapeHtml(job.id)}">继续</button>`
      : '',
  ].join('');

  return `
    <article class="job">
      <div class="job-head">
        <div class="job-main">
          <div class="job-title">${escapeHtml(job.file)}</div>
          <div class="job-meta">
            <span>${escapeHtml(job.model)}</span>
        <span>${escapeHtml(job.target_language)}</span>
        <span>字号 ${escapeHtml(job.subtitle_font_size || 60)}</span>
        <span>背景 ${job.subtitle_background ? `开 ${escapeHtml(job.subtitle_background_opacity || 50)}%` : '关'}</span>
        ${job.dub ? `<span>${escapeHtml(job.dub_voice)}</span>` : ''}
        ${job.batch_id ? `<span>批次 ${escapeHtml(job.batch_id)} · ${escapeHtml(job.position)} / ${escapeHtml(job.total)}</span>` : ''}
        <span>${new Date(job.created_at * 1000).toLocaleString()}</span>
      </div>
        </div>
        <div class="job-side">
          <span class="badge ${job.status}">${status}</span>
          <div class="job-actions">
          ${actionButtons}
            <button class="job-action delete" type="button" data-action="delete" data-job-id="${escapeHtml(job.id)}">删除</button>
          </div>
        </div>
      </div>
      <div class="job-message" title="${escapeHtml(job.message)}">${escapeHtml(job.message)}</div>
      <div class="progress-row" aria-label="任务进度">
        <div class="progress-track">
          <div class="progress-fill ${job.status}" style="width: ${safeProgress}%"></div>
        </div>
        <span>${safeProgress}%</span>
      </div>
      ${downloads ? `<div class="downloads">${downloads}</div>` : ''}
    </article>
  `;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

loadJobs();
setInterval(loadJobs, 2500);
