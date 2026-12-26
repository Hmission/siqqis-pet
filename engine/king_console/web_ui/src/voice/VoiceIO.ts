/**
 * VoiceIO — 硅炁语音交互公共组件 (TS 迁移)
 * 提供：录音(ASR) + 语音合成播放(TTS) + 播放队列 + 麦克风授权
 */

const API_TTS = '/api/voice/tts/synthesize';
const API_ASR = '/api/voice/asr/recognize';
const MAX_RECORD_MS = 60000;

let _micAuthorized: boolean | null = null;
let _currentRecorder: MediaRecorder | null = null;
let _recordingChunks: Blob[] = [];
let _recordingStream: MediaStream | null = null;
let _ttsQueue: { audioBase64: string; format: string }[] = [];
let _ttsPlaying = false;
let _currentAudio: HTMLAudioElement | null = null;

export function isSecureContext(): boolean {
  return (
    location.protocol === 'https:' ||
    location.hostname === 'localhost' ||
    location.hostname === '127.0.0.1'
  );
}

export async function checkMicPermission(): Promise<{ ok: boolean; reason?: string; detail?: string }> {
  if (!isSecureContext()) return { ok: false, reason: 'need_https' };
  if (!navigator.mediaDevices?.getUserMedia) return { ok: false, reason: 'not_supported' };
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    stream.getTracks().forEach((t) => t.stop());
    _micAuthorized = true;
    return { ok: true };
  } catch (e) {
    _micAuthorized = false;
    const err = e as Error;
    if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
      return { ok: false, reason: 'denied' };
    }
    return { ok: false, reason: 'error', detail: err.message };
  }
}

export function getMicDeniedGuide(): string {
  return '麦克风权限被拒绝。请点击浏览器地址栏左侧的锁/信息图标 → 站点设置 → 将麦克风权限改为「允许」，然后刷新页面。';
}

export async function startRecording(onChunk?: (data: Blob) => void): Promise<MediaRecorder> {
  if (_currentRecorder) throw new Error('已在录音中');
  const perm = await checkMicPermission();
  if (!perm.ok) {
    throw new Error(
      perm.reason === 'denied'
        ? getMicDeniedGuide()
        : perm.reason === 'need_https'
        ? '语音输入需要 HTTPS 或 localhost 环境'
        : '浏览器不支持麦克风'
    );
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, sampleRate: 16000, echoCancellation: true, noiseSuppression: true },
  });
  _recordingStream = stream;
  _recordingChunks = [];
  const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm';
  const recorder = new MediaRecorder(stream, { mimeType });
  recorder.ondataavailable = (e) => {
    if (e.data.size > 0) {
      _recordingChunks.push(e.data);
      onChunk?.(e.data);
    }
  };
  recorder.start(250);
  _currentRecorder = recorder;
  setTimeout(() => {
    if (_currentRecorder === recorder) stopRecording();
  }, MAX_RECORD_MS);
  return recorder;
}

export function stopRecording(): Promise<Blob | null> {
  return new Promise((resolve) => {
    if (!_currentRecorder) {
      resolve(null);
      return;
    }
    const recorder = _currentRecorder;
    recorder.onstop = () => {
      const blob = new Blob(_recordingChunks, { type: recorder.mimeType });
      _recordingChunks = [];
      _currentRecorder = null;
      _recordingStream?.getTracks().forEach((t) => t.stop());
      _recordingStream = null;
      resolve(blob);
    };
    recorder.stop();
  });
}

export function isRecording(): boolean {
  return _currentRecorder !== null;
}

export async function recognizeSpeech(
  audioBlob: Blob,
  encoding?: string,
  sampleRate?: number
): Promise<{ ok: boolean; text?: string }> {
  const fd = new FormData();
  const enc = encoding || 'ogg_opus';
  const ext = enc === 'ogg_opus' ? 'ogg' : enc;
  fd.append('audio', audioBlob, `recording.${ext}`);
  fd.append('encoding', enc);
  fd.append('sample_rate', String(sampleRate || 16000));
  const resp = await fetch(API_ASR, { method: 'POST', body: fd });
  if (!resp.ok) throw new Error(`ASR 识别失败 (${resp.status}): ${await resp.text()}`);
  return resp.json();
}

export async function synthesizeSpeech(
  text: string,
  agentId?: string | null,
  opts?: { voice_type?: string; emotion?: string; speed_ratio?: number; encoding?: string }
): Promise<{ ok: boolean; audio_base64?: string; audio_format?: string }> {
  const body: Record<string, unknown> = { text, agent_id: agentId || null };
  if (opts) {
    if (opts.voice_type) body.voice_type = opts.voice_type;
    if (opts.emotion) body.emotion = opts.emotion;
    if (opts.speed_ratio) body.speed_ratio = opts.speed_ratio;
    if (opts.encoding) body.encoding = opts.encoding;
  }
  const resp = await fetch(API_TTS, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!resp.ok) throw new Error(`TTS 合成失败 (${resp.status}): ${await resp.text()}`);
  return resp.json();
}

export function enqueuePlay(audioBase64: string, format?: string): void {
  _ttsQueue.push({ audioBase64, format: format || 'mp3' });
  if (!_ttsPlaying) _playNext();
}

function _playNext(): void {
  if (_ttsQueue.length === 0) {
    _ttsPlaying = false;
    _currentAudio = null;
    return;
  }
  _ttsPlaying = true;
  const item = _ttsQueue.shift()!;
  const audio = new Audio(`data:audio/${item.format};base64,${item.audioBase64}`);
  _currentAudio = audio;
  audio.onended = () => _playNext();
  audio.onerror = () => _playNext();
  audio.play().catch(() => _playNext());
}

export function stopPlayback(): void {
  _ttsQueue = [];
  if (_currentAudio) {
    _currentAudio.pause();
    _currentAudio = null;
  }
  _ttsPlaying = false;
}

export function isPlaying(): boolean {
  return _ttsPlaying;
}

export function stripMarkdown(text: string): string {
  if (!text) return '';
  return text
    .replace(/```[\s\S]*?```/g, '')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/(\*\*|__)(.*?)\1/g, '$2')
    .replace(/(\*|_)(.*?)\1/g, '$2')
    .replace(/~~(.*?)~~/g, '$1')
    .replace(/^>\s+/gm, '')
    .replace(/^[-*+]\s+/gm, '')
    .replace(/^\d+[.、)）]\s*/gm, '')
    .replace(/\|/g, ' ')
    .replace(/^[-:]+$/gm, '')
    .replace(/---+/g, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

export function extractBriefing(markdownText: string, maxLen?: number): string {
  if (!markdownText) return '';
  const max = maxLen || 300;
  const cleaned = stripMarkdown(markdownText);
  const lines = cleaned.split('\n').filter((l) => l.trim());
  const brief: string[] = [];
  let charCount = 0;
  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    brief.push(trimmed);
    charCount += trimmed.length;
    if (charCount >= max) break;
  }
  if (brief.length === 0 && markdownText.length > 0) return stripMarkdown(markdownText).slice(0, max);
  return brief.join('。');
}

export async function speakReply(
  text: string,
  agentId?: string,
  opts?: { emotion?: string }
): Promise<void> {
  let briefing = extractBriefing(text);
  let emotion: string | null = null;
  try {
    const res = await fetch('/api/voice/extract-briefing', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, agent_id: agentId }),
    });
    const data = await res.json();
    if (data.ok && data.briefing) {
      briefing = data.briefing;
      emotion = data.emotion || null;
    }
  } catch {
    /* fallback to local */
  }
  if (!briefing) return;
  try {
    const voiceOpts = { ...opts, emotion: emotion ?? undefined };
    const wsResult = await synthesizeSpeechWS(briefing, agentId, voiceOpts);
    if (wsResult) return;
    const result = await synthesizeSpeech(briefing, agentId, voiceOpts);
    if (result.ok && result.audio_base64) enqueuePlay(result.audio_base64, result.audio_format || 'mp3');
  } catch (e) {
    console.warn('[VoiceIO] 朗读失败:', (e as Error).message);
  }
}

async function synthesizeSpeechWS(
  text: string,
  agentId?: string | null,
  opts?: { emotion?: string | null }
): Promise<{ ok: boolean; chunks: number } | null> {
  const WS_THRESHOLD = 300;
  if (text.length < WS_THRESHOLD) return null;
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${proto}//${location.host}/api/voice/tts/stream`;
  return new Promise((resolve) => {
    try {
      const ws = new WebSocket(wsUrl);
      let chunks = 0;
      ws.onopen = () => {
        ws.send(JSON.stringify({ text, agent_id: agentId || null, emotion: opts?.emotion || null }));
      };
      ws.onmessage = (e) => {
        try {
          const msg = JSON.parse(e.data);
          if (msg.type === 'audio' && msg.audio_base64) {
            enqueuePlay(msg.audio_base64, msg.audio_format || 'mp3');
            chunks++;
          }
          if (msg.type === 'done') resolve({ ok: true, chunks });
          if (msg.type === 'error') resolve(null);
        } catch {}
      };
      ws.onerror = () => resolve(null);
      ws.onclose = () => {
        if (!chunks) resolve(null);
      };
    } catch {
      resolve(null);
    }
  });
}

/** 挂载到 window 供非 React 场景使用 */
export function attachToWindow(): void {
  (window as unknown as Record<string, unknown>).VoiceIO = {
    checkMicPermission,
    getMicDeniedGuide,
    startRecording,
    stopRecording,
    isRecording,
    recognizeSpeech,
    synthesizeSpeech,
    speakReply,
    extractBriefing,
    enqueuePlay,
    stopPlayback,
    isPlaying,
    isSecureContext,
  };
}
