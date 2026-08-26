import { useRef, useState } from 'react';
import { api } from '../api/client';

type Result = {
  task_id: string;
  status: string;
  progress: number;
  stage: string;
  filename: string;
  raw_text?: string;
  timestamp_text?: string;
  duration_seconds?: number;
  processing_seconds?: number;
  quality_status: string;
  error_message?: string;
};

export default function Asr() {
  const [file, setFile] = useState<File>();
  const [result, setResult] = useState<Result>();
  const [error, setError] = useState('');
  const timer = useRef<number | undefined>(undefined);

  async function start() {
    if (!file) return;
    setError('');
    const form = new FormData();
    form.append('video', file);
    try {
      const created = (await api.post('/asr/transcribe', form)).data;
      window.clearInterval(timer.current);
      timer.current = window.setInterval(async () => {
        const current = (await api.get(`/asr/status/${created.task_id}`)).data;
        setResult(current);
        if (['success', 'failed'].includes(current.status)) window.clearInterval(timer.current);
      }, 1000);
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || '无法连接后端服务');
    }
  }

  return <section>
    <header><p className="eyebrow">第二步 · 本地语音识别</p><h1>视频转文字</h1><p>账号结构化解析不会自动下载或识别视频。需要处理内容时，在这里单独选择本地视频。</p></header>
    <div className="panel asr">
      <div className="section-title"><div><h2>选择本地视频</h2></div><span className="badge">仅在本机处理</span></div>
      <div className="drop">
        <input id="video" type="file" accept="video/mp4,.mov,.mkv,.avi" onChange={event => setFile(event.target.files?.[0])} />
        <label htmlFor="video">{file ? file.name : '选择 MP4 / MOV / MKV / AVI 视频'}</label>
        <button disabled={!file || result?.status === 'processing'} onClick={start}>开始转写</button>
      </div>
      {result && <div className="progress"><div><i style={{ width: `${result.progress}%` }} /></div><span>{result.stage} · {result.progress}%</span></div>}
      {error && <p className="error">{error}</p>}
      {result?.status === 'failed' && <p className="error">{result.error_message}</p>}
      {result?.status === 'success' && <div className="result">
        <div className="meta"><span>文件 {result.filename}</span><span>时长 {result.duration_seconds?.toFixed(1) || '—'} 秒</span><span>耗时 {result.processing_seconds} 秒</span><span>质量 {result.quality_status}</span></div>
        <h3>原始 ASR 全文 <button className="text-btn" onClick={() => navigator.clipboard.writeText(result.raw_text || '')}>复制全文</button></h3>
        <pre>{result.raw_text || '未识别到文字'}</pre>
        <h3>时间戳文本</h3><pre>{result.timestamp_text || '当前模型未返回句级时间戳'}</pre>
        <h3>人工校对文本 <small>暂不保存，不覆盖机器原文</small></h3><textarea defaultValue={result.raw_text || ''} />
      </div>}
    </div>
  </section>;
}
