import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api/client';

type Account = {
  account_id: string;
  account_name?: string;
  douyin_id?: string;
  profile_url: string;
  works_count?: number;
  video_folder?: string;
};

type Work = {
  video_id: string;
  title?: string;
  publish_time?: string;
  original_url: string;
  cover_url?: string;
  duration?: number;
  like_count?: number;
  comment_count?: number;
  favorite_count?: number;
  share_count?: number;
  download_status: string;
  download_progress: number;
  download_speed: number;
  download_error?: string;
  download_retry_count: number;
  file_size?: number;
  asr_status: string;
  dialogue_status?: string;
  error_message?: string;
};

type CollectionTask = {
  task_id: string;
  account_id: string;
  status: 'pending' | 'processing' | 'success' | 'failed';
  stage: string;
  collected_count: number;
  total_count?: number;
  collector?: string;
  error_code?: string;
  error_message?: string;
};

type CollectorStatus = {
  installed: boolean;
  login_profile_exists: boolean;
  version?: string;
  max_fast_items: number;
};

type MaterialAction = 'download' | 'download_and_transcribe' | 'transcribe';
type SortOption = 'newest' | 'likes' | 'comments' | 'favorites' | 'shares';
type MaterialTask = {
  task_id: string;
  status: 'pending' | 'processing' | 'success' | 'partial' | 'failed';
  stage: string;
  action: MaterialAction;
  total_count: number;
  completed_count: number;
  failed_count: number;
  download_concurrency: number;
  audio_extract_concurrency: number;
  asr_batch_size: number;
  waiting_download_count: number;
  downloading_count: number;
  downloaded_count: number;
  download_failed_count: number;
  download_skipped_count: number;
  asr_waiting_count: number;
  asr_processing_count: number;
  asr_completed_count: number;
  asr_failed_count: number;
  total_download_speed: number;
  items: { video_id: string; download_status: string; asr_status: string; error_message?: string }[];
};

type MaterialConfig = {
  download_concurrency: number;
  download_concurrency_options: number[];
  download_retry: number;
  audio_extract_concurrency: number;
  asr_batch_size: number;
};

type Transcript = {
  video_id: string;
  raw_text: string;
  timestamp_text: string;
  raw_text_path: string;
  timestamp_text_path: string;
  srt_path?: string;
  dialogue_status: 'pending' | 'processing' | 'success' | 'failed';
  dialogue_model?: string;
  dialogue_error?: string;
  dialogue?: DialogueDraft;
};

type DialogueDraft = {
  story_summary: string;
  speakers: { id: string; name: string; description: string }[];
  turns: { speaker_id: string; text: string; time: string; uncertain: boolean }[];
  model: string;
};

const ACTIVE_ACCOUNT_KEY = 'douyin.activeAccountId';
const shortTitle = (value?: string) => {
  const chars = Array.from(value || '未命名作品');
  return chars.length > 10 ? `${chars.slice(0, 9).join('')}…` : chars.join('');
};
const formatCount = (value?: number) => value == null
  ? '—'
  : value >= 10000
    ? `${(value / 10000).toFixed(value >= 100000 ? 1 : 2)}万`
    : value.toLocaleString('zh-CN');
const formatSize = (value?: number) => value == null ? '—' : value >= 1024 * 1024
  ? `${(value / 1024 / 1024).toFixed(1)} MB`
  : `${Math.ceil(value / 1024)} KB`;
const compactTime = (value: string) => value.replace(/(?:00:)?(\d{2}):(\d{2})\.(\d{3})/g, (_, minute, second, millisecond) => {
  const total = Number(minute) * 60 + Number(second) + Number(millisecond) / 1000;
  return `${total.toFixed(1)}秒`;
}).replace(/\s*--?>\s*/g, '–');

const materialModes: { value: MaterialAction; label: string; note: string; steps: string[] }[] = [
  { value: 'download', label: '补齐缺失视频', note: '已有且完整的 MP4 会自动跳过，不会重复下载', steps: ['视频'] },
  { value: 'download_and_transcribe', label: '下载并转文本', note: '只补缺失视频，已有文本也会自动跳过', steps: ['视频', '全文', '字幕'] },
  { value: 'transcribe', label: '仅转写本地视频', note: '只处理已经下载成功的作品', steps: ['全文', '字幕'] },
];

const statusLabel = (kind: 'download' | 'asr', status: string) => {
  const labels: Record<string, string> = kind === 'download'
    ? { pending: '未下载', downloading: '下载中', success: '已下载', failed: '下载失败' }
    : { pending: '等待识别', extracting: '抽取音频', queued: '排队识别', transcribing: '识别中', processing: '识别中', success: '已转写', failed: '识别失败' };
  return labels[status] || status || '未处理';
};

export default function Works() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [account, setAccount] = useState<Account>();
  const [works, setWorks] = useState<Work[]>([]);
  const [profileUrl, setProfileUrl] = useState('');
  const [collectionTask, setCollectionTask] = useState<CollectionTask>();
  const [collectorStatus, setCollectorStatus] = useState<CollectorStatus>();
  const [collectorMessage, setCollectorMessage] = useState('');
  const [materialTask, setMaterialTask] = useState<MaterialTask>();
  const [materialConfig, setMaterialConfig] = useState<MaterialConfig>();
  const [downloadConcurrency, setDownloadConcurrency] = useState(8);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [action, setAction] = useState<MaterialAction>('download_and_transcribe');
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<SortOption>('newest');
  const [addingAccount, setAddingAccount] = useState(false);
  const [focusedWorkId, setFocusedWorkId] = useState('');
  const [inspectorView, setInspectorView] = useState<'details' | 'text'>('details');
  const [transcript, setTranscript] = useState<Transcript>();
  const [transcriptTab, setTranscriptTab] = useState<'dialogue' | 'evidence'>('dialogue');
  const [evidenceTab, setEvidenceTab] = useState<'raw' | 'timestamp'>('raw');
  const [readerFocus, setReaderFocus] = useState(false);
  const [dialogueLoading, setDialogueLoading] = useState(false);
  const [dialogueError, setDialogueError] = useState('');
  const [error, setError] = useState('');
  const collectionTimer = useRef<number | undefined>(undefined);
  const previewedCollection = useRef('');
  const materialTimer = useRef<number | undefined>(undefined);

  async function loadWorks(accountId: string) {
    const response = await api.get<Work[]>('/douyin/videos', { params: { account_id: accountId } });
    setWorks(response.data);
    setFocusedWorkId(current => response.data.some(work => work.video_id === current) ? current : response.data[0]?.video_id || '');
  }

  async function loadAccount(accountId?: string, knownAccounts?: Account[]) {
    const list = knownAccounts || (await api.get<Account[]>('/douyin/accounts')).data;
    setAccounts(list);
    const preferred = accountId || localStorage.getItem(ACTIVE_ACCOUNT_KEY) || list[0]?.account_id;
    const selected = list.find(item => item.account_id === preferred) || list[0];
    setAccount(selected);
    setSelectedIds(new Set());
    setTranscript(undefined);
    setInspectorView('details');
    setReaderFocus(false);
    if (!selected) {
      setWorks([]);
      return;
    }
    localStorage.setItem(ACTIVE_ACCOUNT_KEY, selected.account_id);
    setProfileUrl(selected.profile_url);
    await loadWorks(selected.account_id);
  }

  useEffect(() => {
    document.body.classList.add('works-fixed-page');
    loadAccount().catch(() => setError('无法读取本地账号数据，请确认后端服务已启动。'));
    api.get<CollectorStatus>('/douyin/collector/status').then(response => setCollectorStatus(response.data)).catch(() => undefined);
    api.get<MaterialConfig>('/douyin/materials-config').then(response => {
      setMaterialConfig(response.data);
      setDownloadConcurrency(response.data.download_concurrency);
    }).catch(() => undefined);
    return () => {
      document.body.classList.remove('works-fixed-page');
      window.clearInterval(collectionTimer.current);
      window.clearInterval(materialTimer.current);
    };
  }, []);

  async function switchAccount(accountId: string) {
    setError('');
    setMaterialTask(undefined);
    setAddingAccount(false);
    await loadAccount(accountId, accounts);
  }

  function beginNewAccount() {
    setAddingAccount(true);
    setProfileUrl('');
    setCollectionTask(undefined);
    setCollectorMessage('');
    setError('');
  }

  async function startCollection(event: FormEvent) {
    event.preventDefault();
    setError('');
    try {
      const created = (await api.post<CollectionTask>('/douyin/collect', { profile_url: profileUrl })).data;
      setCollectionTask(created);
      previewedCollection.current = '';
      window.clearInterval(collectionTimer.current);
      collectionTimer.current = window.setInterval(async () => {
        try {
          const current = (await api.get<CollectionTask>(`/douyin/collect/${created.task_id}`)).data;
          setCollectionTask(current);
          if (current.collected_count > 0) {
            if (previewedCollection.current !== current.task_id) {
              previewedCollection.current = current.task_id;
              await loadAccount(current.account_id);
            } else {
              await loadWorks(current.account_id);
            }
          }
          if (current.status === 'success') {
            window.clearInterval(collectionTimer.current);
            setAddingAccount(false);
            await loadAccount(current.account_id);
            api.get<CollectorStatus>('/douyin/collector/status').then(response => setCollectorStatus(response.data)).catch(() => undefined);
          }
          if (current.status === 'failed') {
            window.clearInterval(collectionTimer.current);
            setError(current.error_message || '账号解析失败');
          }
        } catch (requestError: any) {
          window.clearInterval(collectionTimer.current);
          setError(requestError.response?.data?.detail || '无法读取解析任务状态');
        }
      }, 1500);
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || '无法创建账号解析任务');
    }
  }

  async function openCollectorLogin() {
    try {
      setError('');
      const response = await api.post<{ message: string }>('/douyin/collector/login');
      setCollectorMessage(response.data.message);
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || '无法打开采集器登录窗口');
    }
  }

  async function startMaterialTask(overrideIds?: string[], overrideAction?: MaterialAction) {
    const targetIds = overrideIds || Array.from(selectedIds);
    const targetAction = overrideAction || action;
    if (!account || targetIds.length === 0) return;
    setError('');
    try {
      const created = (await api.post<MaterialTask>('/douyin/materials', {
        account_id: account.account_id,
        video_ids: targetIds,
        action: targetAction,
        download_concurrency: downloadConcurrency,
      })).data;
      setMaterialTask(created);
      window.clearInterval(materialTimer.current);
      materialTimer.current = window.setInterval(async () => {
        try {
          const current = (await api.get<MaterialTask>(`/douyin/materials/${created.task_id}`)).data;
          setMaterialTask(current);
          await loadWorks(account.account_id);
          if (['success', 'partial', 'failed'].includes(current.status)) {
            window.clearInterval(materialTimer.current);
            if (!overrideIds) setSelectedIds(new Set());
          }
        } catch (requestError: any) {
          window.clearInterval(materialTimer.current);
          setError(requestError.response?.data?.detail || '无法读取素材任务状态');
        }
      }, 1800);
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || '无法创建素材处理任务');
    }
  }

  function retryWork(work: Work) {
    const retryAction: MaterialAction = work.download_status === 'failed' ? 'download' : 'transcribe';
    startMaterialTask([work.video_id], retryAction);
  }

  function completeAccountDownloads() {
    if (!works.length) return;
    startMaterialTask(works.map(work => work.video_id), 'download');
  }

  async function openTranscript(videoId: string) {
    try {
      setError('');
      setDialogueError('');
      setFocusedWorkId(videoId);
      setInspectorView('text');
      const data = (await api.get<Transcript>(`/douyin/videos/${videoId}/transcript`)).data;
      setTranscript(data);
      setTranscriptTab('dialogue');
      if (!data.dialogue) await organizeTranscript(videoId);
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || '无法读取转写结果');
    }
  }

  async function organizeTranscript(videoId: string, force = false) {
    try {
      setDialogueLoading(true);
      setDialogueError('');
      const data = (await api.post<Transcript>(`/douyin/videos/${videoId}/dialogue`, null, { params: { force } })).data;
      setTranscript(data);
      setTranscriptTab('dialogue');
    } catch (requestError: any) {
      setDialogueError(requestError.response?.data?.detail || '大模型暂时无法整理对白，请稍后重试。');
    } finally {
      setDialogueLoading(false);
    }
  }

  const visibleWorks = useMemo(() => works.filter(work => {
    if (filter === 'not_downloaded') return work.download_status !== 'success';
    if (filter === 'not_transcribed') return work.asr_status !== 'success';
    if (filter === 'failed') return work.download_status === 'failed' || work.asr_status === 'failed';
    return true;
  }).filter(work => {
    const keyword = search.trim().toLocaleLowerCase('zh-CN');
    if (!keyword) return true;
    return `${work.title || ''} ${work.video_id}`.toLocaleLowerCase('zh-CN').includes(keyword);
  }).sort((left, right) => {
    const values: Record<Exclude<SortOption, 'newest'>, keyof Work> = {
      likes: 'like_count', comments: 'comment_count', favorites: 'favorite_count', shares: 'share_count',
    };
    if (sort === 'newest') return String(right.publish_time || '').localeCompare(String(left.publish_time || ''));
    const field = values[sort];
    return Number(right[field] || 0) - Number(left[field] || 0);
  }), [works, filter, search, sort]);

  const selectedWorks = works.filter(work => selectedIds.has(work.video_id));
  const transcribeBlocked = action === 'transcribe' && selectedWorks.some(work => work.download_status !== 'success');
  const processing = collectionTask?.status === 'pending' || collectionTask?.status === 'processing';
  const materialProcessing = materialTask?.status === 'pending' || materialTask?.status === 'processing';
  const total = account?.works_count ?? works.length;
  const downloaded = works.filter(work => work.download_status === 'success').length;
  const missingDownloads = works.length - downloaded;
  const transcribed = works.filter(work => work.asr_status === 'success').length;
  const failed = works.filter(work => work.download_status === 'failed' || work.asr_status === 'failed').length;
  const filterCounts: Record<string, number> = {
    all: works.length,
    not_downloaded: works.length - downloaded,
    not_transcribed: works.length - transcribed,
    failed,
  };
  const allVisibleSelected = visibleWorks.length > 0 && visibleWorks.every(work => selectedIds.has(work.video_id));

  function toggleVisible() {
    setSelectedIds(current => {
      const next = new Set(current);
      if (allVisibleSelected) visibleWorks.forEach(work => next.delete(work.video_id));
      else visibleWorks.forEach(work => next.add(work.video_id));
      return next;
    });
  }

  function toggleOne(videoId: string) {
    setSelectedIds(current => {
      const next = new Set(current);
      if (next.has(videoId)) next.delete(videoId);
      else next.add(videoId);
      return next;
    });
  }

  const activeMode = materialModes.find(mode => mode.value === action) || materialModes[1];
  const materialProgress = materialTask
    ? Math.min(100, Math.round((materialTask.completed_count + materialTask.failed_count) * 100 / Math.max(materialTask.total_count, 1)))
    : 0;
  const focusedWork = works.find(work => work.video_id === focusedWorkId);
  const inspectorTranscript = transcript?.video_id === focusedWorkId ? transcript : undefined;
  const timestampSegments = (inspectorTranscript?.timestamp_text || '').split(/\n\s*\n/).map(block => {
    const [time, ...content] = block.trim().split(/\r?\n/);
    return { time: time || '', content: content.join('\n') };
  }).filter(segment => segment.time || segment.content);
  const dialogueSpeakerNames = Object.fromEntries((inspectorTranscript?.dialogue?.speakers || []).map(speaker => [speaker.id, speaker.name]));
  const dialogueCopyText = inspectorTranscript?.dialogue
    ? [`故事概括：${inspectorTranscript.dialogue.story_summary}`, '', ...inspectorTranscript.dialogue.turns.map(turn => `${dialogueSpeakerNames[turn.speaker_id] || turn.speaker_id}：${turn.text}`)].join('\n')
    : '';

  return <section className="collection-page media-workspace-page">
    <div className="media-page-title">
      <div><p className="eyebrow">第一步 · 账号数据采集</p><h1>账号素材工作台</h1><span>采集公开数据，整理本地视频，再生成可分析文本。</span></div>
      <div className="media-tallies" aria-label="账号素材进度">
        {[[String(total), '作品'], [String(works.length), '数据'], [String(downloaded), '视频'], [String(transcribed), '文本']].map((item, index) => <div key={item[1]}><i className={`summary-mark s${index}`} /><b>{item[0]}</b><span>{item[1]}</span></div>)}
      </div>
    </div>

    <div className="media-commandbar panel">
      <div className="command-account">
        <span>当前账号</span>
        {accounts.length
          ? <select value={account?.account_id || ''} onChange={event => switchAccount(event.target.value)}>{accounts.map(item => <option key={item.account_id} value={item.account_id}>{item.account_name || item.douyin_id || item.account_id}</option>)}</select>
          : <b>尚未添加</b>}
        <small>{account?.douyin_id ? `抖音号 ${account.douyin_id}` : '粘贴主页链接建立账号库'}</small>
      </div>
      <form className="command-parser" onSubmit={startCollection}>
        <input aria-label="创作者主页链接" required value={profileUrl} onChange={event => { setProfileUrl(event.target.value); setAddingAccount(!account || event.target.value.trim() !== account.profile_url.trim()); }} placeholder="粘贴创作者主页链接或分享文字" />
        <button disabled={processing}>{processing ? '正在采集…' : addingAccount || !account ? '采集新账号' : '更新账号作品'}</button>
      </form>
      <button type="button" className="command-new" onClick={beginNewAccount}>新增账号</button>
      <button type="button" className="command-fill" onClick={completeAccountDownloads} disabled={!works.length || materialProcessing}>{missingDownloads ? `补齐 ${missingDownloads} 条视频` : '检查本地视频'}</button>
      <details className="command-settings">
        <summary>设置</summary>
        <div>
          {collectorStatus && <p><span>采集器</span><b>{collectorStatus.installed ? `v${collectorStatus.version}` : '未安装'}</b><em className={collectorStatus.login_profile_exists ? 'ready' : ''}>{collectorStatus.login_profile_exists ? '登录可用' : '需要登录'}</em>{!collectorStatus.login_profile_exists && <button type="button" onClick={openCollectorLogin}>登录</button>}</p>}
          {account?.video_folder && <p><span>视频目录</span><code>{account.video_folder}</code><button type="button" onClick={() => { navigator.clipboard.writeText(account.video_folder || ''); setCollectorMessage('保存路径已复制'); }}>复制</button></p>}
        </div>
      </details>
      {(collectionTask || error || collectorMessage || (materialTask && !materialProcessing)) && <div className="command-feedback">
        {collectionTask && <span className={collectionTask.status}><i />{collectionTask.stage}{collectionTask.total_count ? ` · ${collectionTask.collected_count}/${collectionTask.total_count}` : ''}</span>}
        {error && <b>{error}</b>}
        {collectorMessage && <em>{collectorMessage}</em>}
        {materialTask && !materialProcessing && <span className={materialTask.status}><i />{materialTask.stage} · {materialTask.completed_count} 条完成{materialTask.download_skipped_count ? `，${materialTask.download_skipped_count} 条跳过` : ''}</span>}
      </div>}
    </div>

    <div className={['media-desk', inspectorView === 'text' ? 'text-mode' : '', readerFocus ? 'reader-focus' : ''].filter(Boolean).join(' ')}>
      <div className="media-records panel">
        <div className="records-toolbar">
          <div><b>作品库</b><span>当前 {visibleWorks.length} · 共 {works.length} 条</span></div>
          <label className="records-search"><span>⌕</span><input value={search} onChange={event => setSearch(event.target.value)} placeholder="搜索标题或作品 ID" /></label>
          <select aria-label="作品排序" value={sort} onChange={event => setSort(event.target.value as SortOption)}><option value="newest">最新发布</option><option value="likes">点赞最高</option><option value="comments">评论最高</option><option value="favorites">收藏最高</option><option value="shares">分享最高</option></select>
        </div>
        <div className="records-filters">
          {[['all', '全部'], ['not_downloaded', '未下载'], ['not_transcribed', '未转写'], ['failed', '失败']].map(item => <button type="button" key={item[0]} className={filter === item[0] ? 'active' : ''} onClick={() => setFilter(item[0])}>{item[1]} <b>{filterCounts[item[0]]}</b></button>)}
          <button type="button" className="select-visible" onClick={toggleVisible} disabled={!visibleWorks.length}>{allVisibleSelected ? '取消当前选择' : '选择当前结果'}</button>
        </div>
        <div className="records-scroll">
          <table className="media-record-table">
            <thead><tr><th className="check-cell"><input type="checkbox" aria-label="选择当前筛选结果" checked={allVisibleSelected} onChange={toggleVisible} /></th><th className="serial-cell">序号</th><th>作品</th><th>发布日期</th><th>互动数据</th><th>素材状态</th></tr></thead>
            <tbody>
              {visibleWorks.map((work, index) => <tr key={work.video_id} tabIndex={0} className={[focusedWorkId === work.video_id ? 'focused-media-row' : '', selectedIds.has(work.video_id) ? 'selected-row' : ''].filter(Boolean).join(' ')} onClick={() => { setFocusedWorkId(work.video_id); setInspectorView('details'); setReaderFocus(false); }} onKeyDown={event => { if (event.key === 'Enter') { setFocusedWorkId(work.video_id); setInspectorView('details'); setReaderFocus(false); } }}>
                <td className="check-cell" onClick={event => event.stopPropagation()}><input type="checkbox" aria-label={`选择第 ${index + 1} 条作品`} checked={selectedIds.has(work.video_id)} onChange={() => toggleOne(work.video_id)} /></td>
                <td className="serial-cell" title={`当前排序第 ${index + 1} 条`}><span>{String(index + 1).padStart(2, '0')}</span></td>
                <td className="media-record-title">{work.cover_url ? <img src={work.cover_url} alt="" /> : <span>影</span>}<div><b>{shortTitle(work.title)}</b><small>{work.video_id}</small></div></td>
                <td className="record-date">{work.publish_time || '—'}</td>
                <td><div className="record-metrics"><span>赞 <b>{formatCount(work.like_count)}</b></span><span>评 <b>{formatCount(work.comment_count)}</b></span><span>藏 <b>{formatCount(work.favorite_count)}</b></span><span>享 <b>{formatCount(work.share_count)}</b></span></div></td>
                <td><div className="record-stages" aria-label="素材处理状态"><span className="done">数据</span><span className={work.download_status}>视频</span><span className={work.asr_status}>文本</span><span className={work.dialogue_status === 'success' ? 'success' : 'pending'}>对白</span></div>{work.download_status === 'downloading' && <div className="record-transfer"><i style={{ width: `${work.download_progress || 0}%` }} /><span>{work.download_progress || 0}% · {(work.download_speed || 0).toFixed(1)} MB/s</span></div>}</td>
              </tr>)}
              {!visibleWorks.length && <tr><td colSpan={6} className="empty-row">{works.length ? '没有符合条件的作品，请调整搜索或筛选。' : '粘贴创作者主页链接，建立第一个作品库。'}</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      <div className="media-inspector panel">
        {focusedWork ? <>
          <div className="inspector-identity">{focusedWork.cover_url ? <img src={focusedWork.cover_url} alt="" /> : <span>影</span>}<div><small>作品检查器</small><h2>{focusedWork.title || focusedWork.video_id}</h2><p>{focusedWork.video_id}</p></div></div>
          <div className="inspector-tabs"><button type="button" className={inspectorView === 'details' ? 'active' : ''} onClick={() => { setInspectorView('details'); setReaderFocus(false); }}>作品详情</button><button type="button" className={inspectorView === 'text' ? 'active' : ''} disabled={focusedWork.asr_status !== 'success'} onClick={() => inspectorTranscript ? setInspectorView('text') : openTranscript(focusedWork.video_id)}>文本工作区</button></div>
          {inspectorView === 'details' ? <div className="inspector-body">
            <div className="inspector-metrics">{[['点赞', focusedWork.like_count], ['评论', focusedWork.comment_count], ['收藏', focusedWork.favorite_count], ['分享', focusedWork.share_count]].map(item => <div key={item[0]}><span>{item[0]}</span><b>{formatCount(item[1] as number | undefined)}</b></div>)}</div>
            <div className="inspector-flow"><article className="done"><i>1</i><div><b>公开数据</b><span>标题、日期与互动数据已保存</span></div></article><article className={focusedWork.download_status === 'success' ? 'done' : focusedWork.download_status}><i>2</i><div><b>{statusLabel('download', focusedWork.download_status)}</b><span>{focusedWork.download_status === 'success' ? `${formatSize(focusedWork.file_size)} · 本地 MP4` : '需要时再下载到作者目录'}</span></div></article><article className={focusedWork.asr_status === 'success' ? 'done' : focusedWork.asr_status}><i>3</i><div><b>{statusLabel('asr', focusedWork.asr_status)}</b><span>{focusedWork.asr_status === 'success' ? '原始全文、时间戳与 SRT 已生成' : '使用本地模型生成可分析文本'}</span></div></article></div>
            <div className="inspector-actions"><a href={focusedWork.original_url} target="_blank" rel="noreferrer"><span>抖音原作</span><b>打开原始页面 ↗</b></a><button type="button" disabled={focusedWork.asr_status !== 'success'} onClick={() => openTranscript(focusedWork.video_id)}><span>对白整理</span><b>{focusedWork.asr_status === 'success' ? (focusedWork.dialogue_status === 'success' ? '查看整理结果 →' : 'AI 整理说话顺序 →') : '等待视频转文字'}</b></button></div>
            {(focusedWork.download_status === 'failed' || focusedWork.asr_status === 'failed') && <button className="inspector-retry" onClick={() => retryWork(focusedWork)}>重新处理失败任务</button>}
          </div> : <div className="inspector-text-view">
            {inspectorTranscript ? <>
              <div className="inspector-textbar dialogue-textbar"><button className={transcriptTab === 'dialogue' ? 'active' : ''} onClick={() => setTranscriptTab('dialogue')}>对白整理</button><button className={transcriptTab === 'evidence' ? 'active' : ''} onClick={() => setTranscriptTab('evidence')}>校对依据</button><span className={inspectorTranscript.dialogue ? 'dialogue-ready' : ''}>{inspectorTranscript.dialogue ? `AI 已整理 · ${inspectorTranscript.dialogue.speakers.length}人` : '等待整理'}</span><button className="reader-focus-toggle" onClick={() => setReaderFocus(value => !value)}>{readerFocus ? '返回列表' : '专注'}</button><button className="copy" disabled={transcriptTab === 'dialogue' && !inspectorTranscript.dialogue} onClick={() => navigator.clipboard.writeText(transcriptTab === 'dialogue' ? dialogueCopyText : evidenceTab === 'raw' ? inspectorTranscript.raw_text : inspectorTranscript.timestamp_text)}>复制</button></div>
              {transcriptTab === 'evidence' && <div className="evidence-switch"><span>机器原始结果</span><button className={evidenceTab === 'raw' ? 'active' : ''} onClick={() => setEvidenceTab('raw')}>连续全文</button><button className={evidenceTab === 'timestamp' ? 'active' : ''} onClick={() => setEvidenceTab('timestamp')}>分段时间戳 · {timestampSegments.length}</button></div>}
              <div className={`inspector-reader ${transcriptTab === 'dialogue' ? 'dialogue-reader' : ''}`}>
                {transcriptTab === 'dialogue' ? dialogueLoading ? <div className="dialogue-loading"><i /><b>大模型正在分辨说话人</b><p>整理角色、对白顺序和故事概括，完成后会自动保存。</p></div> : dialogueError ? <div className="dialogue-failure"><b>对白暂未整理成功</b><p>{dialogueError}</p><button onClick={() => organizeTranscript(focusedWork.video_id, true)}>重新整理</button></div> : inspectorTranscript.dialogue ? <div className="dialogue-draft">
                  <header><div><span>故事概括</span><b>{inspectorTranscript.dialogue.speakers.length} 位说话者</b></div><button onClick={() => organizeTranscript(focusedWork.video_id, true)}>重新整理</button><p>{inspectorTranscript.dialogue.story_summary || '模型没有返回故事概括。'}</p></header>
                  <div className="dialogue-cast">{inspectorTranscript.dialogue.speakers.map((speaker, index) => <div key={speaker.id} data-tone={index % 6}><i>{speaker.id}</i><p><b>{speaker.name}</b><span>{speaker.description || '身份待确认'}</span></p></div>)}</div>
                  <div className="dialogue-turns">{inspectorTranscript.dialogue.turns.map((turn, index) => { const speakerIndex = Math.max(0, inspectorTranscript.dialogue!.speakers.findIndex(speaker => speaker.id === turn.speaker_id)); const speaker = inspectorTranscript.dialogue!.speakers[speakerIndex]; return <article key={`${turn.speaker_id}-${index}`} data-tone={speakerIndex % 6}><i>{turn.speaker_id}</i><div><h4>{speaker?.name || `角色${turn.speaker_id}`}{turn.uncertain && <em>待确认</em>}</h4><p>{turn.text}</p>{turn.time && <time>{compactTime(turn.time)}</time>}</div></article>; })}</div>
                </div> : <div className="dialogue-failure"><b>还没有对白整理</b><p>让大模型判断说话顺序并整理成 A、B、C 对白；原始转写会完整保留。</p><button onClick={() => organizeTranscript(focusedWork.video_id)}>开始整理对白</button></div>
                : evidenceTab === 'raw' ? <pre>{inspectorTranscript.raw_text || '没有识别到语音内容'}</pre> : <div className="inspector-timestamps compact-timestamps">{timestampSegments.map((segment, index) => <article key={`${segment.time}-${index}`}><time>{compactTime(segment.time)}</time><p>{segment.content || '此时间段没有识别到文本'}</p></article>)}</div>}
              </div>
              <footer>{transcriptTab === 'dialogue' ? `对白角色由 AI 根据文字语义推断 · ${inspectorTranscript.dialogue_model || inspectorTranscript.dialogue?.model || '等待整理'} · 标记“待确认”的内容建议人工检查` : '机器原始识别结果 · 不会被对白整理覆盖'}</footer>
            </> : <div className="inspector-empty"><b>正在读取文本</b><p>识别结果加载后会显示在这里。</p></div>}
          </div>}
        </> : <div className="inspector-empty"><b>选择一条作品</b><p>右侧会显示数据、处理状态和识别文本。</p></div>}
      </div>
    </div>

    {selectedIds.size > 0 && !materialProcessing && <div className="batch-context" role="toolbar" aria-label="批量处理">
      <div className="batch-count"><span>已选作品</span><strong><b>{selectedIds.size}</b> 条</strong></div>
      <label className="batch-mode"><span>处理方式</span><select value={action} onChange={event => setAction(event.target.value as MaterialAction)} disabled={materialProcessing}>{materialModes.map(mode => <option key={mode.value} value={mode.value}>{mode.label}</option>)}</select></label>
      <div className="batch-output"><span>将生成</span><div>{activeMode.steps.map(step => <i key={step}>{step}</i>)}</div></div>
      <details className="batch-concurrency"><summary>并发 {downloadConcurrency}</summary><select value={downloadConcurrency} onChange={event => setDownloadConcurrency(Number(event.target.value))}>{(materialConfig?.download_concurrency_options || [5, 8, 10, 15]).map(value => <option key={value} value={value}>{value} 路</option>)}</select></details>
      {transcribeBlocked && <em className="batch-warning">所选作品包含未下载视频</em>}
      <button className="batch-run" disabled={materialProcessing || transcribeBlocked} onClick={() => startMaterialTask()}><span>{materialProcessing ? '处理中…' : '开始处理'}</span><b>{selectedIds.size} 条</b></button>
      <button className="batch-clear" title="清除全部选择" aria-label="清除全部选择" onClick={() => setSelectedIds(new Set())}>×</button>
    </div>}

    {materialTask && materialProcessing && <div className="job-dock" role="status"><div><i /><b>{materialTask.stage}</b><span>{materialTask.completed_count + materialTask.failed_count}/{materialTask.total_count}</span></div><div className="job-progress-shell" aria-label={`总进度 ${materialProgress}%`}><div className="job-progress-label"><span>总进度</span><b>{materialProgress}%</b></div><div className="job-progress-track"><i style={{ width: `${materialProgress}%` }} /><em style={{ left: `${materialProgress}%` }} /></div></div><div className="job-dock-counters"><span>下载中 <b>{materialTask.downloading_count}</b></span><span>已有跳过 <b>{materialTask.download_skipped_count || 0}</b></span><span>识别中 <b>{materialTask.asr_processing_count}</b></span><span>文本完成 <b>{materialTask.asr_completed_count}</b></span><span className="speed">{materialTask.total_download_speed.toFixed(1)} MB/s</span></div></div>}
  </section>;
}
