import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api/client';

type Account = { account_id: string; account_name?: string; douyin_id?: string };
type Evidence = { start?: string; end?: string; text?: string };
type Pattern = { name?: string; description?: string; evidence?: Evidence };
type Work = {
  video_id: string; title?: string; publish_time?: string; original_url: string; duration?: number;
  metrics: Record<'like_count' | 'comment_count' | 'favorite_count' | 'share_count', number | null>;
  performance_score?: number; performance_level?: string; performance_rank?: number; score_coverage?: number;
  analysis_status: string; content_type?: string; summary?: string; patterns: Record<string, Pattern>;
  text_stats: { text_characters?: number; characters_per_minute?: number; sentence_count?: number; conflict_keyword_hits?: number; reversal_keyword_hits?: number };
  interaction_evidence: { age_days?: number; velocity_score?: number; intent_label: string; insight: string; intent_scores: Record<string, number> };
  speech_evidence: { segment_count: number; first_voice_seconds?: number; speech_seconds?: number; speech_coverage?: number; long_pause_count: number; average_segment_seconds?: number; characters_per_minute?: number; pace_label: string; speaker_count?: number; turn_count?: number; uncertain_turn_ratio?: number };
  narrative_evidence: { score: number; label: string; signals: string[]; dimension_scores: Record<string, number>; hook?: string; conflict?: string; ending?: string };
  evidence_quality: { score: number; grade: string; available: string[]; missing: string[] };
  reuse_assessment: { score: number; label: string; production_fit: number; reason: string };
  raw_text?: string;
};
type Source = { video_id: string; title?: string; original_url?: string; performance_level?: string; performance_score?: number; evidence?: Evidence };
type Comparison = {
  category: string; name: string; description?: string; counts: Record<string, number>;
  high_rate: number; low_rate: number; difference: number; verdict: string; verdict_label: string; confidence: string;
  evidence: Source[]; counterexamples: Source[];
};
type Workbench = {
  account_id: string; basis: string; limitations: string[];
  summary: { work_count: number; transcript_count: number; analyzed_count: number; group_counts: Record<string, number>; evidence_grade_counts: Record<string, number>; reuse_counts: Record<string, number> };
  works: Work[]; comparisons: Comparison[];
};
type UserDecision = 'undecided' | 'adopt' | 'test_pool' | 'mechanism_only' | 'rejected';
type Candidate = {
  mechanism_id: string; category: string; name: string; description?: string; confidence: string;
  system_recommendation: string; system_recommendation_label: string; user_decision: UserDecision; user_note?: string;
  formula: string; reusable_core: string[]; must_change: string[]; forbidden_copy: string[]; evidence: Source[]; counterexamples: Source[];
  evidence_strength?: number; reuse_feasibility?: number; decision_quadrant?: string; originality_risk?: string;
};
type MechanismResponse = { candidates: Candidate[] };
type ContentTask = {
  task_id: string; status: 'pending' | 'processing' | 'success' | 'partial' | 'failed';
  stage: string; total_count: number; completed_count: number; failed_count: number; error_message?: string;
};

const ACTIVE_ACCOUNT_KEY = 'douyin.activeAccountId';
const patternOrder = ['开场钩子', '人物关系', '核心冲突', '情绪曲线', '反转与结尾', '台词风格', '内容题材'];
const metricLabels = { like_count: '赞', comment_count: '评', favorite_count: '藏', share_count: '享' } as const;
const decisionLabels: Record<UserDecision, string> = { undecided: '未决定', adopt: '已入策略库', test_pool: '测试池', mechanism_only: '只借机制', rejected: '已淘汰' };

function compactNumber(value?: number | null) {
  if (value === null || value === undefined) return '—';
  if (value >= 10000) return `${(value / 10000).toFixed(value >= 100000 ? 1 : 2).replace(/\.0$/, '')}万`;
  return value.toLocaleString('zh-CN');
}

function compactTitle(value?: string, length = 18) {
  const text = (value || '未命名作品').trim();
  return text.length > length ? `${text.slice(0, length)}…` : text;
}

function formatDuration(value?: number) {
  if (!value) return '时长未知';
  const seconds = Math.round(value);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

export default function Analysis() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [account, setAccount] = useState<Account>();
  const [data, setData] = useState<Workbench>();
  const [mechanisms, setMechanisms] = useState<MechanismResponse>();
  const [tab, setTab] = useState<'works' | 'compare' | 'library'>('works');
  const [selectedWorkId, setSelectedWorkId] = useState('');
  const [workEvidenceView, setWorkEvidenceView] = useState<'overview' | 'interaction' | 'speech' | 'structure'>('overview');
  const [selectedComparisonKey, setSelectedComparisonKey] = useState('');
  const [levelFilter, setLevelFilter] = useState('全部');
  const [search, setSearch] = useState('');
  const [contentTask, setContentTask] = useState<ContentTask>();
  const [error, setError] = useState('');
  const timer = useRef<number | undefined>(undefined);

  async function loadResults(accountId: string) {
    const response = await api.get<Workbench>('/douyin/account-analysis/workbench', { params: { account_id: accountId } });
    const workbench = response.data;
    if (!workbench || typeof workbench !== 'object' || !Array.isArray(workbench.works) || !Array.isArray(workbench.comparisons)) {
      setData(undefined);
      setMechanisms(undefined);
      setError('本机后端还是旧版本。请关闭旧的 Workflow 窗口后重新双击 start.bat。');
      return;
    }
    setError('');
    setData(workbench);
    setSelectedWorkId(current => workbench.works.some(item => item.video_id === current) ? current : workbench.works[0]?.video_id || '');
    setSelectedComparisonKey(current => workbench.comparisons.some(item => `${item.category}|${item.name}` === current) ? current : workbench.comparisons[0] ? `${workbench.comparisons[0].category}|${workbench.comparisons[0].name}` : '');
    try {
      setMechanisms((await api.get<MechanismResponse>('/douyin/account-analysis/mechanisms', { params: { account_id: accountId } })).data);
    } catch (requestError: any) {
      if (requestError.response?.status === 404) setMechanisms(undefined);
      else throw requestError;
    }
  }

  async function loadAccount(accountId?: string, knownAccounts?: Account[]) {
    const list = knownAccounts || (await api.get<Account[]>('/douyin/accounts')).data;
    setAccounts(list);
    const preferred = accountId || localStorage.getItem(ACTIVE_ACCOUNT_KEY) || list[0]?.account_id;
    const current = list.find(item => item.account_id === preferred) || list[0];
    setAccount(current);
    setData(undefined);
    setMechanisms(undefined);
    setContentTask(undefined);
    if (!current) return;
    localStorage.setItem(ACTIVE_ACCOUNT_KEY, current.account_id);
    await loadResults(current.account_id);
  }

  useEffect(() => {
    loadAccount().catch(() => setError('无法读取账号分析数据'));
    return () => window.clearInterval(timer.current);
  }, []);

  async function runAnalysis() {
    if (!account) return;
    try {
      setError('');
      const created = (await api.post<ContentTask>('/douyin/account-analysis/run', { account_id: account.account_id })).data;
      setContentTask(created);
      window.clearInterval(timer.current);
      timer.current = window.setInterval(async () => {
        try {
          const current = (await api.get<ContentTask>(`/douyin/account-analysis/jobs/${created.task_id}`)).data;
          setContentTask(current);
          if (['success', 'partial', 'failed'].includes(current.status)) {
            window.clearInterval(timer.current);
            await loadResults(account.account_id);
            if (current.status === 'failed') setError(current.error_message || '内容分析失败');
          }
        } catch (requestError: any) {
          window.clearInterval(timer.current);
          setError(requestError.response?.data?.detail || '无法读取分析进度');
        }
      }, 1200);
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || '无法创建内容分析任务');
    }
  }

  async function saveDecision(candidate: Candidate, nextDecision: UserDecision) {
    if (!account) return;
    try {
      await api.patch(`/douyin/account-analysis/mechanisms/${candidate.mechanism_id}`, {
        account_id: account.account_id,
        user_decision: nextDecision,
        user_note: candidate.user_note || '',
      });
      await loadResults(account.account_id);
      if (nextDecision === 'adopt') setTab('library');
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || '无法保存策略选择');
    }
  }

  const selectedWork = data?.works.find(item => item.video_id === selectedWorkId);
  const selectedComparison = data?.comparisons.find(item => `${item.category}|${item.name}` === selectedComparisonKey);
  const relatedCandidate = selectedComparison && mechanisms?.candidates.find(item => item.category === selectedComparison.category && item.name === selectedComparison.name);
  const library = (mechanisms?.candidates || []).filter(item => ['adopt', 'test_pool', 'mechanism_only'].includes(item.user_decision));
  const filteredWorks = useMemo(() => (data?.works || []).filter(item => {
    if (levelFilter !== '全部' && item.performance_level !== levelFilter) return false;
    const keyword = search.trim().toLowerCase();
    if (!keyword) return true;
    return `${item.title || ''} ${item.content_type || ''} ${Object.values(item.patterns).map(pattern => pattern.name).join(' ')}`.toLowerCase().includes(keyword);
  }), [data, levelFilter, search]);
  const processing = contentTask?.status === 'pending' || contentTask?.status === 'processing';

  return <section className="content-lab">
    <header>
      <p className="eyebrow">第二步 · 账号内容及分析</p>
      <h1>内容证据评审台</h1>
      <p>不用画面模型。把账号表现、发布时间、互动意图、叙事机制和对白节奏放在同一条证据链里，再判断是否值得复用。</p>
    </header>

    <div className="lab-console panel">
      <label>当前账号<select value={account?.account_id || ''} onChange={event => loadAccount(event.target.value, accounts)}>{accounts.map(item => <option key={item.account_id} value={item.account_id}>{item.account_name || item.douyin_id || item.account_id}</option>)}</select></label>
      <div className="lab-basis"><span>当前证据链</span><b>表现校正 + 叙事 + 对白节奏</b><small>{data?.basis || '互动、发布时间、时长、ASR时间戳与对白角色'}</small></div>
      <div className="lab-limit"><i />不读取视频画面；播放量、完播率和观看时长缺失时明确标注，不做推测。</div>
      <button onClick={runAnalysis} disabled={!data?.summary.transcript_count || processing}>{processing ? '正在分析…' : data?.summary.analyzed_count ? '更新内容判断' : '开始内容判断'}</button>
      {contentTask && <div className={`lab-progress ${contentTask.status}`}><span>{contentTask.stage}</span><progress value={contentTask.completed_count + contentTask.failed_count} max={contentTask.total_count || data?.summary.transcript_count || 1} /><b>{contentTask.completed_count + contentTask.failed_count}/{contentTask.total_count || data?.summary.transcript_count || 0}</b></div>}
    </div>

    {data && <>
      <div className="lab-summary">
        <div><span>作品样本</span><strong>{data.summary.work_count}</strong><small>仅做账号内比较</small></div>
        <div><span>A/B级证据</span><strong>{(data.summary.evidence_grade_counts.A || 0) + (data.summary.evidence_grade_counts.B || 0)}</strong><small>字段、文本与时间戳较完整</small></div>
        <div className="high"><span>高表现</span><strong>{data.summary.group_counts['高表现'] || 0}</strong><small>时间校正后的前 20%</small></div>
        <div className="reuse"><span>适合拆解</span><strong>{data.summary.reuse_counts['适合拆解'] || 0}</strong><small>表现与制作适配分开判断</small></div>
      </div>

      <nav className="lab-tabs" aria-label="分析步骤">
        <button className={tab === 'works' ? 'active' : ''} onClick={() => setTab('works')}><b>1</b><span>作品体检<small>表现、节奏和证据质量</small></span></button>
        <button className={tab === 'compare' ? 'active' : ''} onClick={() => setTab('compare')}><b>2</b><span>机制对照<small>高低表现正反例验证</small></span></button>
        <button className={tab === 'library' ? 'active' : ''} onClick={() => setTab('library')}><b>3</b><span>策略决策<small>{library.length} 条已进入后续创作</small></span></button>
      </nav>

      {tab === 'works' && <>
        <div className="work-filters panel">
          <div>{['全部', '高表现', '中表现', '低表现'].map(level => <button key={level} className={levelFilter === level ? 'active' : ''} onClick={() => setLevelFilter(level)}>{level}</button>)}</div>
          <input value={search} onChange={event => setSearch(event.target.value)} placeholder="搜索标题、题材或文本规律" />
          <span>显示 {filteredWorks.length} 条</span>
        </div>
        <div className="work-evidence-grid">
          <div className="work-rank-list panel">
            <div className="work-rank-head"><span>排名 / 作品</span><span>主要信号</span><span>建议</span></div>
            {filteredWorks.map(work => <button key={work.video_id} className={selectedWorkId === work.video_id ? 'active' : ''} onClick={() => { setSelectedWorkId(work.video_id); setWorkEvidenceView('overview'); }}>
              <span className="work-identity"><i>{work.performance_rank ? String(work.performance_rank).padStart(2, '0') : '—'}</i><b title={work.title}>{compactTitle(work.title)}</b><small>{work.publish_time || '发布时间未知'} · {formatDuration(work.duration)}</small></span>
              <span className="work-primary-signal"><small>互动更偏向</small><b>{work.interaction_evidence.intent_label}</b><em>{work.evidence_quality.grade}级证据</em></span>
              <span className="work-verdicts"><i className={work.reuse_assessment.label}>{work.reuse_assessment.label}</i><small>{work.performance_level || '数据不足'} · {work.performance_score?.toFixed(0) || '—'}</small></span>
            </button>)}
            {!filteredWorks.length && <p className="lab-list-empty">没有符合当前筛选条件的作品。</p>}
          </div>

          {selectedWork && <article className="work-text-sheet panel">
            <div className="work-sheet-head"><div><span>#{selectedWork.performance_rank || '—'} · {selectedWork.performance_level || '数据不足'}</span><h2>{selectedWork.title || '未命名作品'}</h2><p>{selectedWork.publish_time || '发布时间未知'} · {formatDuration(selectedWork.duration)} · {selectedWork.content_type || '题材待识别'}</p></div><a href={selectedWork.original_url} target="_blank" rel="noreferrer">打开原作品 ↗</a></div>
            <nav className="work-evidence-tabs" aria-label="作品证据类型">{([['overview', '判断概览'], ['interaction', '互动依据'], ['speech', '对白节奏'], ['structure', '台词结构']] as const).map(item => <button key={item[0]} className={workEvidenceView === item[0] ? 'active' : ''} onClick={() => setWorkEvidenceView(item[0])}>{item[1]}</button>)}</nav>
            {workEvidenceView === 'overview' && <div className="decision-focus"><div className="decision-copy"><span>系统建议</span><h3>{selectedWork.reuse_assessment.label}</h3><p>{selectedWork.reuse_assessment.reason}</p></div><div className="decision-numbers"><div><span>内容表现</span><strong>{selectedWork.performance_score?.toFixed(0) || '—'}</strong><small>{selectedWork.performance_level || '数据不足'}</small></div><div><span>证据等级</span><strong>{selectedWork.evidence_quality.grade}</strong><small>{selectedWork.evidence_quality.score} 分</small></div></div><section><span>为什么这样判断</span><p>{selectedWork.interaction_evidence.insight}；对白节奏为{selectedWork.speech_evidence.pace_label}，叙事结构为“{selectedWork.narrative_evidence.label}”。</p></section><section><span>当前证据</span><div>{selectedWork.evidence_quality.available.map(item => <i key={item}>{item}</i>)}</div>{selectedWork.evidence_quality.missing.length > 0 && <small>仍缺：{selectedWork.evidence_quality.missing.join('、')}</small>}</section>{selectedWork.summary && <section><span>故事概括</span><p>{selectedWork.summary}</p></section>}</div>}
            {workEvidenceView === 'interaction' && <section className="evidence-block interaction-block single-evidence"><header><div><span>互动意图</span><h3>{selectedWork.interaction_evidence.intent_label}</h3></div><b>{selectedWork.interaction_evidence.age_days ? `发布 ${Math.round(selectedWork.interaction_evidence.age_days)} 天` : '日期未知'}</b></header><p>{selectedWork.interaction_evidence.insight}</p><div className="signal-bars">{Object.entries(selectedWork.interaction_evidence.intent_scores).map(([name, value]) => <div key={name}><span>{name}</span><i><b style={{ width: `${value}%` }} /></i><em>{Math.round(value)}</em></div>)}</div><footer>{(Object.keys(metricLabels) as (keyof typeof metricLabels)[]).map(key => <span key={key}>{metricLabels[key]} <b>{compactNumber(selectedWork.metrics[key])}</b></span>)}</footer></section>}
            {workEvidenceView === 'speech' && <section className="evidence-block speech-block single-evidence"><header><div><span>对白节奏</span><h3>{selectedWork.speech_evidence.pace_label}</h3></div><b>不分析画面</b></header><div className="speech-grid"><div><span>每分钟</span><b>{selectedWork.speech_evidence.characters_per_minute ? `${Math.round(selectedWork.speech_evidence.characters_per_minute)}字` : '—'}</b></div><div><span>人声覆盖</span><b>{selectedWork.speech_evidence.speech_coverage !== undefined ? `${Math.round(selectedWork.speech_evidence.speech_coverage * 100)}%` : '—'}</b></div><div><span>说话角色</span><b>{selectedWork.speech_evidence.speaker_count || '—'}</b></div><div><span>对白轮次</span><b>{selectedWork.speech_evidence.turn_count || '—'}</b></div><div><span>长停顿</span><b>{selectedWork.speech_evidence.long_pause_count}</b></div><div><span>首句出现</span><b>{selectedWork.speech_evidence.first_voice_seconds !== undefined ? `${selectedWork.speech_evidence.first_voice_seconds}s` : '—'}</b></div></div><footer>叙事结构 {selectedWork.narrative_evidence.score} 分 · {selectedWork.narrative_evidence.label}</footer></section>}
            {workEvidenceView === 'structure' && <><section className="text-structure"><h3>台词结构证据</h3>{patternOrder.map(category => {
              const pattern = selectedWork.patterns[category];
              if (!pattern) return null;
              return <div key={category}><span>{category}</span><b>{pattern.name}</b><p>{pattern.description}</p>{pattern.evidence?.text && <blockquote><time>{pattern.evidence.start} → {pattern.evidence.end}</time>{pattern.evidence.text}</blockquote>}</div>;
            })}</section><details className="raw-transcript"><summary>查看机器原始全文 · {selectedWork.text_stats.text_characters || 0} 字</summary><p>{selectedWork.raw_text || '当前作品没有可用文本。'}</p></details></>}
          </article>}
        </div>
      </>}

      {tab === 'compare' && <div className="compare-grid">
        <div className="comparison-list panel">
          <div className="comparison-list-head"><span>文本规律</span><span>高 / 低</span><span>结论</span></div>
          {data.comparisons.map(item => <button key={`${item.category}|${item.name}`} className={selectedComparisonKey === `${item.category}|${item.name}` ? 'active' : ''} onClick={() => setSelectedComparisonKey(`${item.category}|${item.name}`)}>
            <span><small>{item.category}</small><b>{item.name}</b></span>
            <span className="rate-pair"><i>{Math.round(item.high_rate * 100)}%</i><i>{Math.round(item.low_rate * 100)}%</i></span>
            <em className={`comparison-verdict ${item.verdict}`}>{item.verdict_label}</em>
          </button>)}
        </div>
        {selectedComparison && <article className="comparison-sheet panel">
          <div className="comparison-title"><div><span>{selectedComparison.category} · 可信度 {selectedComparison.confidence}</span><h2>{selectedComparison.name}</h2><p>{selectedComparison.description}</p></div><em className={`comparison-verdict ${selectedComparison.verdict}`}>{selectedComparison.verdict_label}</em></div>
          {relatedCandidate && <div className="axis-decision"><header><div><span>系统双轴判断</span><h3>{relatedCandidate.decision_quadrant || relatedCandidate.system_recommendation_label}</h3></div><em>{relatedCandidate.system_recommendation_label}</em></header><div><label>表现证据 <b>{relatedCandidate.evidence_strength ?? '—'}</b></label><i><b style={{ width: `${relatedCandidate.evidence_strength || 0}%` }} /></i><small>来自账号内高低表现差异、样本数和互动意图</small></div><div className="reuse"><label>复用可行性 <b>{relatedCandidate.reuse_feasibility ?? '—'}</b></label><i><b style={{ width: `${relatedCandidate.reuse_feasibility || 0}%` }} /></i><small>机制质量、生产适配和迁移难度；原创风险 {relatedCandidate.originality_risk || '待确认'}</small></div></div>}
          <div className="contrast-meter">
            <div><span>高表现组</span><strong>{selectedComparison.counts['高表现']}/{data.summary.group_counts['高表现'] || 0}</strong><i><b style={{ width: `${selectedComparison.high_rate * 100}%` }} /></i><small>{Math.round(selectedComparison.high_rate * 100)}% 出现</small></div>
            <div className="low"><span>低表现组</span><strong>{selectedComparison.counts['低表现']}/{data.summary.group_counts['低表现'] || 0}</strong><i><b style={{ width: `${selectedComparison.low_rate * 100}%` }} /></i><small>{Math.round(selectedComparison.low_rate * 100)}% 出现</small></div>
          </div>
          <p className="contrast-conclusion">{selectedComparison.verdict === 'recommended' ? '这个规律在高表现组明显更常见，可以作为可复用结构。' : selectedComparison.verdict === 'test' ? '高表现组更常见，但样本还不够稳定，建议先进入测试池。' : selectedComparison.verdict === 'not_recommended' ? '这个规律在低表现组出现更多，不建议作为主策略。' : '高低表现组没有形成清晰差异，暂时不能证明它有效。'}</p>
          <div className="source-columns">
            <section><h3>高表现证据</h3>{selectedComparison.evidence.length ? selectedComparison.evidence.map(source => <a key={source.video_id} href={source.original_url} target="_blank" rel="noreferrer"><b>{compactTitle(source.title, 14)}</b><small>{source.evidence?.start} → {source.evidence?.end}</small><p>{source.evidence?.text || '文本证据待补充'}</p></a>) : <p className="no-source">高表现组暂时没有对应证据。</p>}</section>
            <section className="counter"><h3>低表现对照</h3>{selectedComparison.counterexamples.length ? selectedComparison.counterexamples.map(source => <a key={source.video_id} href={source.original_url} target="_blank" rel="noreferrer"><b>{compactTitle(source.title, 14)}</b><small>{source.evidence?.start} → {source.evidence?.end}</small><p>{source.evidence?.text || '文本证据待补充'}</p></a>) : <p className="no-source">低表现组没有出现这一规律。</p>}</section>
          </div>
          {relatedCandidate ? <div className="strategy-decision"><div><b>最终由你决定</b><span>系统当前建议：{relatedCandidate.system_recommendation_label} · 你的选择：{decisionLabels[relatedCandidate.user_decision]}</span></div><button onClick={() => saveDecision(relatedCandidate, 'adopt')}>加入策略库</button><button className="test" onClick={() => saveDecision(relatedCandidate, 'test_pool')}>加入测试池</button><button className="mechanism" onClick={() => saveDecision(relatedCandidate, 'mechanism_only')}>只借机制</button><button className="reject" onClick={() => saveDecision(relatedCandidate, 'rejected')}>不采用</button></div> : <p className="candidate-missing">更新内容判断后，才可以把这条规律加入策略库。</p>}
        </article>}
      </div>}

      {tab === 'library' && <div className="strategy-library">
        <div className="library-head panel"><div><span>已确认策略</span><h2>{library.length} 条</h2></div><p>这里只保留你做过决定的规律。第三页将读取“策略库、测试池、只借机制”三类结果。</p><button onClick={() => setTab('compare')}>继续对照判断</button></div>
        {library.length ? <div className="library-cards">{library.map(item => <article className="panel" key={item.mechanism_id}><div><span>{item.category} · {decisionLabels[item.user_decision]}</span><em>证据 {item.evidence_strength ?? '—'} / 复用 {item.reuse_feasibility ?? '—'}</em></div><h3>{item.name}</h3><b>{item.formula}</b><section><span>可以复用</span>{item.reusable_core.slice(0, 3).map(value => <p key={value}>{value}</p>)}</section><section className="change"><span>创作时必须更换</span>{item.must_change.slice(0, 3).map(value => <p key={value}>{value}</p>)}</section><button onClick={() => saveDecision(item, 'rejected')}>移出策略库</button></article>)}</div> : <div className="panel library-empty"><b>还没有选定策略</b><p>先到“机制对照”查看双轴证据，再决定加入策略库、测试池或只借机制。</p><button onClick={() => setTab('compare')}>开始判断</button></div>}
      </div>}
    </>}

    {!data && !error && <div className="panel lab-loading">正在读取字段和文本分析数据…</div>}
    {error && <p className="error">{error}</p>}
  </section>;
}
