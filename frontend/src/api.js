import {createSHA256} from 'hash-wasm';

export async function api(path, method = 'GET', body, signal) {
  const response = await fetch('/api/v1' + path, {
    method, signal, credentials: 'same-origin',
    ...(body === undefined ? {} : {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}),
  });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.detail || 'HTTP_' + response.status);
    error.status = response.status;
    throw error;
  }
  return data;
}

function uploadPart(url, content, signal, progress) {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', '/api/v1' + url);
    let idleTimer;
    const abort = () => xhr.abort();
    const watchForStall = () => {
      clearTimeout(idleTimer);
      idleTimer = setTimeout(() => {
        reject(new Error('NETWORK'));
        xhr.abort();
      }, 60000);
    };
    signal.addEventListener('abort', abort, {once: true});
    xhr.onloadend = () => {
      clearTimeout(idleTimer);
      signal.removeEventListener('abort', abort);
    };
    xhr.upload.onprogress = event => {
      watchForStall();
      progress(event.loaded);
    };
    xhr.onload = () => {
      if (xhr.status === 204) return resolve();
      let code;
      try {code = JSON.parse(xhr.responseText).detail;} catch {}
      reject(Object.assign(new Error(code || 'HTTP_' + xhr.status), {status: xhr.status}));
    };
    xhr.onerror = () => reject(new Error('NETWORK'));
    xhr.onabort = () => reject(new DOMException('Upload interrupted', 'AbortError'));
    watchForStall();
    xhr.send(content);
  });
}

export async function uploadFile(file, signal, onProgress, onId) {
  const hash = await createSHA256();
  for (let offset = 0; offset < file.size; offset += 4 * 1024 * 1024) {
    signal.throwIfAborted();
    hash.update(new Uint8Array(await file.slice(offset, offset + 4 * 1024 * 1024).arrayBuffer()));
  }
  hash.update(new TextEncoder().encode(file.name));
  const session = await api('/uploads/init', 'POST', {
    filename: file.name, size: file.size, resume_key: hash.digest(),
  }, signal);
  onId(session.id);
  if (session.audio_id) {
    onProgress(1);
    return session.id;
  }
  const base = '/uploads/' + session.id;
  const done = new Set(session.received);
  const chunk = session.chunk_size;
  let sent = session.received.reduce((sum, index) => sum + Math.min(chunk, file.size - index * chunk), 0);
  onProgress(sent / file.size);
  for (let i = 0; i < session.part_count; i++) {
    if (done.has(i)) continue;
    // WebKit may send a file-backed Blob slice from offset zero in XHR.
    const data = await file.slice(i * chunk, (i + 1) * chunk).arrayBuffer();
    let attempt = 0;
    while (true) {
      signal.throwIfAborted();
      try {
        await uploadPart(base + '/parts/' + i, data, signal, bytes => onProgress(Math.min(.999, (sent + bytes) / file.size)));
        break;
      } catch (error) {
        attempt++;
        if (error.name === 'AbortError' || attempt >= 3 || (error.status >= 400 && error.status < 500 && error.status !== 429)) throw error;
        await new Promise(resolve => setTimeout(resolve, 450 * attempt));
      }
    }
    sent += data.size;
    onProgress(sent / file.size);
  }
  await api(base + '/complete', 'POST', undefined, signal);
  return session.id;
}

export async function download(job, options) {
  const exp = await api('/analysis/' + job + '/export', 'POST', options);
  const link = document.createElement('a');
  link.href = exp.url;
  link.download = exp.filename;
  document.body.append(link);
  link.click();
  link.remove();
}
