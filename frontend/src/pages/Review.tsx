import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';

type Character = { name: string; identity: string; goal: string; personality: string; visualAnchor: string };
type Shot = {
  id: string; duration: number; scene: string; storyFunction: string; shotSize: string; cameraMove: string;
  visual: string; action: string; expression: string; speaker: string; dialogue: string; delivery: string;
  sound: string; strategyId: string; note: string; locked: boolean;
};
type WritingProject = {
  projectId: string; updatedAt: string; title: string; idea: string; genre: string; ending: string;
  targetDuration: number; synopsis: string; characters: Character[]; shots: Shot[];
};
type ReviewState = {
  logicConfirmed: boolean; riskConfirmed: boolean; wordingConfirmed: boolean;
  note: string; decision: 'draft' | 'changes' | 'approved'; updatedAt: string;
  hasApprovedSnapshot?: boolean;
};
type CheckItem = { id: string; label: string; scope: string; status: 'pass' | 'warn' | 'pending'; detail: string };

const ACTIVE_ACCOUNT_KEY = 'douyin.activeAccountId';
const PROJECTS_PREFIX = 'douyin.writingProjects.';
const ACTIVE_PROJECT_PREFIX = 'douyin.activeWritingProject.';
const REVIEW_PREFIX = 'douyin.review.';
const SPEECH_RATE = 3;

function emptyReview(): ReviewState {
  return { logicConfirmed: false, riskConfirmed: false, wordingConfirmed: false, note: '', decision: 'draft', updatedAt: '' };
}

function readProjects(accountId: string): WritingProject[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(PROJECTS_PREFIX + accountId) || '[]');
    return Array.isArray(parsed) ? parsed : [];
  } catch { return []; }
}

function writeProjects(accountId: string, projects: WritingProject[]) {
  localStorage.setItem(PROJECTS_PREFIX + accountId, JSON.stringify(projects));
}

async function saveProjectToDatabase(accountId: string, project: WritingProject) {
  return (await api.put<WritingProject>(`/generation/projects/${encodeURIComponent(project.projectId)}`, {
    account_id: accountId,
    project,
  })).data;
}

async function syncProjectsWithDatabase(accountId: string) {
  const localProjects = localStorage.getItem(PROJECTS_PREFIX + accountId) ? readProjects(accountId) : [];
  const remoteProjects = (await api.get<WritingProject[]>('/generation/projects', { params: { account_id: accountId } })).data;
  const merged = new Map(remoteProjects.map(item => [item.projectId, item]));
  const uploads: Promise<WritingProject | null>[] = [];
  localProjects.forEach(local => {
    const remote = merged.get(local.projectId);
    if (!remote || (Date.parse(local.updatedAt) || 0) > (Date.parse(remote.updatedAt) || 0)) {
      merged.set(local.projectId, local);
      uploads.push(saveProjectToDatabase(accountId, local).catch((error: any) => {
        if (error.response?.status === 410) {
          merged.delete(local.projectId);
          return null;
        }
        throw error;
      }));
    }
  });
  (await Promise.all(uploads)).forEach(item => { if (item) merged.set(item.projectId, item); });
  const projects = [...merged.values()].sort((a, b) => (Date.parse(b.updatedAt) || 0) - (Date.parse(a.updatedAt) || 0));
  writeProjects(accountId, projects);
  return projects;
}

function readReview(accountId: string, projectId: string): ReviewState {
  try {
    return { ...emptyReview(), ...JSON.parse(localStorage.getItem(`${REVIEW_PREFIX}${accountId}.${projectId}`) || '{}') };
  } catch { return emptyReview(); }
}

function formatTime(seconds: number) {
  const safe = Math.max(0, Math.round(seconds));
  return `${String(Math.floor(safe / 60)).padStart(2, '0')}:${String(safe % 60).padStart(2, '0')}`;
}

function chineseLength(value: string) {
  return [...(value || '')].filter(char => /[\u4e00-\u9fff]/.test(char)).length;
}

function renderFinalText(project: WritingProject) {
  let cursor = 0;
  const shots = project.shots.flatMap((shot, index) => {
    const start = cursor; cursor += Number(shot.duration || 0);
    return [
      `镜头 ${String(index + 1).padStart(2, '0')}｜${formatTime(start)}—${formatTime(cursor)}｜${shot.storyFunction}`,
      `场景：${shot.scene}｜${shot.shotSize} · ${shot.cameraMove}`,
      `画面：${shot.visual}`,
      `动作：${shot.action}`,
      `神情：${shot.expression}`,
      `台词：${shot.dialogue ? `${shot.speaker || '角色'}：${shot.dialogue}` : '无'}`,
      `声音：${shot.sound || '无'}`,
      shot.note ? `备注：${shot.note}` : '',
      '',
    ];
  });
  return [
    `《${project.title}》`, `类型：${project.genre}`, `结尾：${project.ending}`, `目标时长：${project.targetDuration} 秒`, '',
    `故事梗概：${project.synopsis}`, '', '人物设定：',
    ...project.characters.map(item => `${item.name}｜${item.identity}｜目标：${item.goal}｜性格：${item.personality}`), '', ...shots,
  ].filter(item => item !== undefined).join('\n');
}

export default function Review() {
  const navigate = useNavigate();
  const [accountId] = useState(() => localStorage.getItem(ACTIVE_ACCOUNT_KEY) || '');
  const [projects, setProjects] = useState<WritingProject[]>(() => readProjects(localStorage.getItem(ACTIVE_ACCOUNT_KEY) || ''));
  const [projectId, setProjectId] = useState(() => {
    const account = localStorage.getItem(ACTIVE_ACCOUNT_KEY) || '';
    return localStorage.getItem(ACTIVE_PROJECT_PREFIX + account) || readProjects(account)[0]?.projectId || '';
  });
  const project = projects.find(item => item.projectId === projectId) || projects[0];
  const [review, setReview] = useState<ReviewState>(() => readReview(accountId, projectId));
  const [selectedShotId, setSelectedShotId] = useState(project?.shots[0]?.id || '');
  const [message, setMessage] = useState('');

  useEffect(() => {
    if (!accountId) return;
    let active = true;
    syncProjectsWithDatabase(accountId).then(refreshed => {
      if (!active) return;
      setProjects(refreshed);
      if (!refreshed.some(item => item.projectId === projectId)) setProjectId(refreshed[0]?.projectId || '');
    }).catch(() => setMessage('数据库暂不可用，当前显示浏览器中的备份。'));
    return () => { active = false; };
  }, [accountId]);

  useEffect(() => {
    if (!accountId || !projectId) return;
    const local = readReview(accountId, projectId);
    setReview(local);
    setSelectedShotId(project?.shots[0]?.id || '');
    api.get<ReviewState>(`/generation/projects/${encodeURIComponent(projectId)}/review`, { params: { account_id: accountId } })
      .then(async response => {
        const remote = response.data;
        if (local.updatedAt && !remote.updatedAt) {
          await api.put(`/generation/projects/${encodeURIComponent(projectId)}/review`, {
            account_id: accountId,
            project_id: projectId,
            logic_confirmed: local.logicConfirmed,
            risk_confirmed: local.riskConfirmed,
            wording_confirmed: local.wordingConfirmed,
            note: local.note,
            decision: local.decision,
          });
          setReview(local);
        } else {
          setReview(remote);
          localStorage.setItem(`${REVIEW_PREFIX}${accountId}.${projectId}`, JSON.stringify(remote));
        }
      })
      .catch(() => setMessage('审核记录暂时从浏览器备份读取。'));
  }, [accountId, projectId]);

  const timeline = useMemo(() => {
    let cursor = 0;
    return (project?.shots || []).map((shot, index) => {
      const start = cursor; cursor += Number(shot.duration || 0);
      return { shot, index, start, end: cursor };
    });
  }, [project]);
  const selected = timeline.find(item => item.shot.id === selectedShotId) || timeline[0];

  const automaticChecks = useMemo<CheckItem[]>(() => {
    if (!project) return [];
    const total = timeline.at(-1)?.end || 0;
    const overrun = timeline.filter(({ shot }) => chineseLength(shot.dialogue) > Math.max(1, Math.floor(shot.duration * SPEECH_RATE)));
    const incomplete = timeline.filter(({ shot }) => !shot.scene || !shot.visual || !shot.action || !shot.expression || (!shot.dialogue && !shot.sound));
    const characterNames = new Set(project.characters.map(item => item.name));
    const unknown = [...new Set(project.shots.map(item => item.speaker).filter(name => name && !['旁白', '画外音'].includes(name) && !characterNames.has(name)))];
    const stages = new Set(project.shots.map(item => item.storyFunction).filter(Boolean));
    const first = project.shots[0];
    return [
      { id: 'duration', label: '成片时长', scope: '自动检查', status: total === project.targetDuration ? 'pass' : 'warn', detail: total === project.targetDuration ? `${total} 秒，与目标一致` : `当前 ${total} 秒，目标 ${project.targetDuration} 秒` },
      { id: 'hook', label: '前三秒钩子', scope: '自动检查', status: first && first.duration <= 3 && first.storyFunction === '开场钩子' ? 'pass' : 'warn', detail: first && first.duration <= 3 ? `首镜 ${first.duration} 秒，钩子位置正确` : '首镜需要控制在 1—3 秒并明确异常事件' },
      { id: 'dialogue', label: '台词可说性', scope: '自动检查', status: overrun.length ? 'warn' : 'pass', detail: overrun.length ? `${overrun.length} 镜台词超过口播容量：${overrun.slice(0, 4).map(item => item.index + 1).join('、')}` : '全部台词符合每秒约 3 字的容量' },
      { id: 'fields', label: '镜头完整度', scope: '自动检查', status: incomplete.length ? 'warn' : 'pass', detail: incomplete.length ? `${incomplete.length} 镜缺少画面、动作、神情或声音` : `${project.shots.length} 镜字段完整` },
      { id: 'characters', label: '人物一致性', scope: '自动检查', status: unknown.length ? 'warn' : 'pass', detail: unknown.length ? `人物表缺少：${unknown.join('、')}` : `${project.characters.length} 位角色与说话人一致` },
      { id: 'structure', label: '故事结构', scope: '自动检查', status: stages.size >= 6 && project.synopsis.trim().length >= 60 ? 'pass' : 'warn', detail: stages.size < 6 ? `当前只覆盖 ${stages.size} 个阶段，推进不完整` : project.synopsis.trim().length < 60 ? `已覆盖 ${stages.size} 个阶段，但故事梗概只有 ${project.synopsis.trim().length} 字，需要补清因果和结局` : `覆盖 ${stages.size} 个故事阶段，梗概信息完整` },
    ];
  }, [project, timeline]);

  const manualChecks: CheckItem[] = project ? [
    { id: 'logic', label: '证据与因果', scope: '需要你确认', status: review.logicConfirmed ? 'pass' : 'pending', detail: review.logicConfirmed ? '已确认：关键证据能推出反转结论' : '核对欠条、转账、口述等证据是否真正支持结论' },
    { id: 'risk', label: '内容与权益', scope: '需要你确认', status: review.riskConfirmed ? 'pass' : 'pending', detail: review.riskConfirmed ? '已确认：没有明显违规或照搬风险' : '核对敏感内容、真实人物映射和参考作品复刻风险' },
    { id: 'wording', label: '最终文字', scope: '需要你确认', status: review.wordingConfirmed ? 'pass' : 'pending', detail: review.wordingConfirmed ? '已确认：标题、台词和结尾可以定稿' : '最后通读人物称呼、错字、台词语气和结尾落点' },
  ] : [];
  const checks = [...automaticChecks, ...manualChecks];
  const blockerCount = automaticChecks.filter(item => item.status === 'warn').length;
  const pendingCount = manualChecks.filter(item => item.status === 'pending').length;
  const passedCount = checks.filter(item => item.status === 'pass').length;
  const canApprove = !!project?.shots.length && blockerCount === 0 && pendingCount === 0;

  async function persist(next: ReviewState, feedback = '审核记录已保存') {
    const saved = { ...next, updatedAt: new Date().toISOString() };
    setReview(saved);
    localStorage.setItem(`${REVIEW_PREFIX}${accountId}.${projectId}`, JSON.stringify(saved));
    try {
      const response = (await api.put<ReviewState>(`/generation/projects/${encodeURIComponent(projectId)}/review`, {
        account_id: accountId,
        project_id: projectId,
        logic_confirmed: saved.logicConfirmed,
        risk_confirmed: saved.riskConfirmed,
        wording_confirmed: saved.wordingConfirmed,
        note: saved.note,
        decision: saved.decision,
      })).data;
      setReview(response);
      localStorage.setItem(`${REVIEW_PREFIX}${accountId}.${projectId}`, JSON.stringify(response));
      setMessage(feedback === '已通过定稿' ? '已通过定稿，并保存正式版本快照' : `${feedback} · 已写入数据库`);
    } catch {
      setMessage(`${feedback} · 数据库暂不可用，浏览器已有备份`);
    }
  }

  async function exportApproved() {
    try {
      const approved = (await api.get<WritingProject>(`/generation/projects/${encodeURIComponent(projectId)}/approved`, { params: { account_id: accountId } })).data;
      const blob = new Blob([renderFinalText(approved)], { type: 'text/plain;charset=utf-8' });
      const href = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = href;
      anchor.download = `${approved.title || '审核定稿'}.txt`;
      anchor.click();
      URL.revokeObjectURL(href);
      setMessage('已导出审核通过时保存的正式版本');
    } catch (requestError: any) {
      setMessage(requestError.response?.data?.detail || '暂时无法读取定稿版本');
    }
  }

  function toggleManual(field: 'logicConfirmed' | 'riskConfirmed' | 'wordingConfirmed') {
    persist({ ...review, [field]: !review[field], decision: 'draft' }, '确认状态已更新');
  }

  if (!project) return <section className="review-empty panel"><span>第四步 · 审核</span><h1>还没有可以审核的文字项目</h1><p>先在第三步生成或建立一份分镜文字，再回到这里完成定稿。</p><button onClick={() => navigate('/generation')}>前往剧本生成</button></section>;

  return <section className="review-studio">
    <header className="review-intro">
      <div><p className="eyebrow">第四步 · 审核</p><h1>定稿审核台</h1></div>
      <p>机器负责找格式问题，你负责判断证据、人物和结尾是否真的成立。</p>
      <div className={`review-verdict ${canApprove ? 'ready' : blockerCount ? 'blocked' : 'waiting'}`}><span>{canApprove ? '可以定稿' : blockerCount ? '需要修改' : '等待确认'}</span><b>{passedCount}/{checks.length}</b><small>检查已通过</small></div>
    </header>

    <div className="review-toolbar panel">
      <label><span>当前文字项目</span><select value={project.projectId} onChange={event => { setProjectId(event.target.value); localStorage.setItem(ACTIVE_PROJECT_PREFIX + accountId, event.target.value); }}>{projects.map(item => <option key={item.projectId} value={item.projectId}>{item.title || '未命名项目'}</option>)}</select></label>
      <div className="review-meta"><span>{project.genre}</span><span>{project.ending}</span><span>{project.shots.length} 镜</span><span>{timeline.at(-1)?.end || 0} 秒</span>{review.hasApprovedSnapshot && <span className="snapshot">已有定稿快照</span>}</div>
      <div className="review-toolbar-actions"><button className="ghost" onClick={() => navigate('/generation')}>返回修改</button><button className="secondary" disabled={!review.hasApprovedSnapshot} onClick={exportApproved}>导出定稿</button><button className="secondary" onClick={() => persist(review)}>保存审核</button></div>
    </div>

    {message && <div className="review-toast">{message}</div>}

    <div className="review-workbench">
      <div className="review-gate panel">
        <div className="review-gate-head"><div><span>RELEASE GATE</span><h2>定稿门</h2></div><b>{passedCount}<small> / {checks.length}</small></b></div>
        <div className="gate-track" aria-hidden="true">{checks.map(item => <i key={item.id} className={item.status} />)}</div>
        <div className="review-checks">
          {checks.map(item => <article key={item.id} className={item.status}>
            <div><span>{item.scope}</span><b>{item.label}</b><em>{item.status === 'pass' ? '通过' : item.status === 'warn' ? '修改' : '确认'}</em></div>
            <p>{item.detail}</p>
            {item.id === 'logic' && <button onClick={() => toggleManual('logicConfirmed')}>{review.logicConfirmed ? '取消确认' : '确认因果成立'}</button>}
            {item.id === 'risk' && <button onClick={() => toggleManual('riskConfirmed')}>{review.riskConfirmed ? '取消确认' : '确认内容安全'}</button>}
            {item.id === 'wording' && <button onClick={() => toggleManual('wordingConfirmed')}>{review.wordingConfirmed ? '取消确认' : '确认文字定稿'}</button>}
          </article>)}
        </div>
      </div>

      <div className="review-document panel">
        <div className="review-document-head"><div><span>FINAL TEXT</span><h2>{project.title}</h2><p>{project.synopsis}</p></div><div><b>{project.characters.length}</b><span>人物</span></div></div>
        <div className="review-characters">{project.characters.map(item => <span key={item.name}><b>{item.name}</b>{item.identity}</span>)}</div>
        <div className="review-timeline-head"><b>逐镜定稿</b><span>点击镜头查看完整内容</span></div>
        <div className="review-timeline">
          {timeline.map(item => <button key={item.shot.id} className={selected?.shot.id === item.shot.id ? 'active' : ''} onClick={() => setSelectedShotId(item.shot.id)}>
            <i>{String(item.index + 1).padStart(2, '0')}</i><span><small>{formatTime(item.start)}—{formatTime(item.end)} · {item.shot.storyFunction}</small><b>{item.shot.dialogue ? `${item.shot.speaker || '角色'}：${item.shot.dialogue}` : item.shot.action || item.shot.visual}</b></span><em>{item.shot.duration}s</em>
          </button>)}
        </div>
      </div>

      <div className="review-inspector panel">
        {selected ? <>
          <div className="review-inspector-head"><span>镜头 {String(selected.index + 1).padStart(2, '0')}</span><b>{formatTime(selected.start)}—{formatTime(selected.end)}</b><small>{selected.shot.storyFunction}</small></div>
          <dl><div><dt>场景</dt><dd>{selected.shot.scene}</dd></div><div><dt>画面</dt><dd>{selected.shot.visual}</dd></div><div><dt>动作与神情</dt><dd>{selected.shot.action}<br />{selected.shot.expression}</dd></div><div className="spoken"><dt>台词</dt><dd>{selected.shot.dialogue ? <><b>{selected.shot.speaker || '角色'}</b>{selected.shot.dialogue}</> : '无台词'}</dd></div><div><dt>声音</dt><dd>{selected.shot.sound || '未填写'}</dd></div><div><dt>连续性备注</dt><dd>{selected.shot.note || '无'}</dd></div></dl>
        </> : <p>选择一个镜头查看详情。</p>}
        <label className="review-note"><span>审核备注</span><textarea value={review.note} onChange={event => setReview(current => ({ ...current, note: event.target.value }))} placeholder="记录需要回到第三步修改的具体位置…" /></label>
        <div className="review-decision"><button className="secondary" onClick={() => persist({ ...review, decision: 'changes' }, '已标记为退回修改')}>退回修改</button><button disabled={!canApprove} onClick={() => persist({ ...review, decision: 'approved' }, '已通过定稿')}>通过定稿</button></div>
      </div>
    </div>
  </section>;
}
