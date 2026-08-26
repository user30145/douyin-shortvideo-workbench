import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';

type Account = { account_id: string; account_name?: string; douyin_id?: string };
type Strategy = {
  strategy_id: string; strategy_name: string; category: string; decision: string;
  score: number; formula: string;
};
type StrategyLibrary = { account_id: string; strategy_count: number; strategies: Strategy[] };
type Character = { name: string; identity: string; goal: string; personality: string; visualAnchor: string };
type Shot = {
  id: string; duration: number; scene: string; storyFunction: string;
  shotSize: string; cameraMove: string; visual: string; action: string;
  expression: string; speaker: string; dialogue: string; delivery: string;
  sound: string; strategyId: string; note: string; locked: boolean;
};
type StrategySlot = 'hook' | 'relationship' | 'conflict' | 'ending' | 'theme' | 'expression';
type StrategyRecipe = Record<StrategySlot, string>;
type WritingProject = {
  projectId: string; updatedAt: string;
  title: string; idea: string; genre: string; ending: string; targetDuration: number;
  shotLength: number; strategyMode: 'auto' | 'manual'; strategyRecipe: StrategyRecipe;
  synopsis: string; characters: Character[]; shots: Shot[];
  revision?: number;
};
type GenerationStatus = { configured: boolean; model: string };
type GeneratedTimeline = {
  title: string; synopsis: string; total_duration: number; model: string; warnings: string[];
  characters: { name: string; identity: string; goal: string; personality: string; visual_anchor: string }[];
  shots: {
    duration: number; scene: string; story_function: string; shot_size: string; camera_move: string;
    visual: string; action: string; expression: string; speaker: string; dialogue: string;
    delivery: string; sound: string; strategy_id: string; note: string;
  }[];
};

const ACTIVE_ACCOUNT_KEY = 'douyin.activeAccountId';
const LEGACY_STORAGE_PREFIX = 'douyin.writingDemo.';
const PROJECTS_PREFIX = 'douyin.writingProjects.';
const ACTIVE_PROJECT_PREFIX = 'douyin.activeWritingProject.';
const REVIEW_PREFIX = 'douyin.review.';
const SPEECH_CHARS_PER_SECOND = 192.4 / 60;
const generationPhases = ['整理故事逻辑', '生成逐镜文字', '检查证据与人物', '优化可说性'];
const storyStages = [
  ['开场钩子', 0.08], ['人物与目标', 0.20], ['冲突建立', 0.38], ['冲突升级', 0.58],
  ['信息揭示', 0.72], ['情绪高潮', 0.88], ['结果兑现', 0.96], ['结尾悬念', 1],
] as const;
const strategySlots: { id: StrategySlot; label: string; categories: string[]; phase: string; optional?: boolean }[] = [
  { id: 'hook', label: '开场方式', categories: ['开场钩子'], phase: '只控制前 1—3 秒' },
  { id: 'relationship', label: '人物关系', categories: ['人物关系'], phase: '确定主要人物组合' },
  { id: 'conflict', label: '冲突机制', categories: ['核心冲突'], phase: '控制中段冲突升级' },
  { id: 'ending', label: '结尾方式', categories: ['反转与结尾'], phase: '只控制最后两个镜头' },
  { id: 'theme', label: '题材修饰', categories: ['内容题材'], phase: '统一故事题材', optional: true },
  { id: 'expression', label: '表达节奏', categories: ['情绪曲线', '台词风格'], phase: '统一情绪或台词节奏', optional: true },
];

function blankRecipe(): StrategyRecipe {
  return { hook: '', relationship: '', conflict: '', ending: '', theme: '', expression: '' };
}

function blankProject(): WritingProject {
  return {
    projectId: `project-${Date.now()}-${Math.random().toString(16).slice(2)}`,
    updatedAt: new Date().toISOString(),
    title: '未命名文字项目', idea: '', genre: '都市情感', ending: '悬念结尾', targetDuration: 60,
    shotLength: 3, strategyMode: 'auto', strategyRecipe: blankRecipe(), synopsis: '', characters: [], shots: [],
  };
}

function readProject(raw: string | null): WritingProject {
  if (!raw) return blankProject();
  try {
    const saved = JSON.parse(raw) as Partial<WritingProject>;
    return {
      ...blankProject(), ...saved,
      projectId: saved.projectId || `project-${Date.now()}-${Math.random().toString(16).slice(2)}`,
      updatedAt: saved.updatedAt || new Date().toISOString(),
      strategyMode: saved.strategyMode || 'auto',
      strategyRecipe: { ...blankRecipe(), ...(saved.strategyRecipe || {}) },
      characters: saved.characters || [], shots: saved.shots || [],
    };
  } catch {
    return blankProject();
  }
}

function readProjects(accountId: string): WritingProject[] {
  try {
    const stored = JSON.parse(localStorage.getItem(PROJECTS_PREFIX + accountId) || '[]');
    if (Array.isArray(stored) && stored.length) return stored.map(item => readProject(JSON.stringify(item)));
  } catch { /* migrate the legacy single draft below */ }
  const legacy = localStorage.getItem(LEGACY_STORAGE_PREFIX + accountId);
  return legacy ? [readProject(legacy)] : [blankProject()];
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
  const hasLocalProjects = Boolean(localStorage.getItem(PROJECTS_PREFIX + accountId) || localStorage.getItem(LEGACY_STORAGE_PREFIX + accountId));
  const localProjects = hasLocalProjects ? readProjects(accountId) : [];
  const remoteProjects = (await api.get<WritingProject[]>('/generation/projects', { params: { account_id: accountId } })).data;
  const merged = new Map(remoteProjects.map(item => [item.projectId, readProject(JSON.stringify(item))]));
  const uploads: Promise<WritingProject | null>[] = [];
  localProjects.forEach(local => {
    const remote = merged.get(local.projectId);
    const localTime = Date.parse(local.updatedAt || '') || 0;
    const remoteTime = Date.parse(remote?.updatedAt || '') || 0;
    if (!remote || localTime > remoteTime) {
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
  const uploaded = await Promise.all(uploads);
  uploaded.forEach(item => { if (item) merged.set(item.projectId, readProject(JSON.stringify(item))); });
  const projects = [...merged.values()].sort((a, b) => (Date.parse(b.updatedAt) || 0) - (Date.parse(a.updatedAt) || 0));
  const ensured = projects.length ? projects : [blankProject()];
  if (!projects.length) ensured[0] = await saveProjectToDatabase(accountId, ensured[0]);
  writeProjects(accountId, ensured);
  return ensured;
}

function upsertProject(accountId: string, project: WritingProject) {
  const saved = { ...project, updatedAt: new Date().toISOString() };
  const currentProjects = readProjects(accountId);
  const nextProjects = currentProjects.some(item => item.projectId === saved.projectId)
    ? currentProjects.map(item => item.projectId === saved.projectId ? saved : item)
    : [saved, ...currentProjects];
  writeProjects(accountId, nextProjects);
  return nextProjects;
}

function slotCandidates(slot: StrategySlot, strategies: Strategy[]) {
  const definition = strategySlots.find(item => item.id === slot)!;
  return strategies.filter(strategy => definition.categories.includes(strategy.category));
}

function matchTerms(strategy: Strategy, project: WritingProject) {
  const source = `${project.idea}${project.genre}${project.ending}`;
  return strategy.strategy_name.split(/[+＋、/→\s]+/).map(item => item.trim()).filter(item => item.length >= 2 && source.includes(item));
}

function strategyMatchScore(strategy: Strategy, project: WritingProject) {
  let result = strategy.score;
  result += matchTerms(strategy, project).length * 24;
  const source = `${project.idea}${project.genre}${project.ending}`;
  if (strategy.category === '内容题材' && (source.includes(strategy.strategy_name) || project.genre.includes(strategy.strategy_name))) result += 32;
  if (strategy.category === '反转与结尾' && source.includes(strategy.strategy_name.replace('结尾', ''))) result += 28;
  if (strategy.category === '开场钩子' && /真相|秘密|发现|为何|为什么|谁|竟然/.test(source) && /疑问|悬念|物证/.test(strategy.strategy_name + strategy.formula)) result += 18;
  return result;
}

function optionalStrategyRelevant(strategy: Strategy, project: WritingProject) {
  const source = `${project.idea}${project.genre}${project.ending}`;
  if (matchTerms(strategy, project).length) return true;
  if (strategy.category === '内容题材') {
    if (/家庭|亲情/.test(strategy.strategy_name) && /母亲|父亲|孩子|家人|家庭|长辈/.test(source)) return true;
    if (/爱情|婚姻/.test(strategy.strategy_name) && /恋爱|爱情|婚姻|丈夫|妻子|情侣/.test(source)) return true;
  }
  if (strategy.category === '台词风格' || strategy.category === '情绪曲线') {
    return /快节奏|慢节奏|高密度|舒缓|压抑|爆发|争吵|对白/.test(source);
  }
  return false;
}

function autoRecipe(project: WritingProject, strategies: Strategy[]): StrategyRecipe {
  const recipe = blankRecipe();
  strategySlots.forEach(slot => {
    const ranked = slotCandidates(slot.id, strategies).sort((a, b) => strategyMatchScore(b, project) - strategyMatchScore(a, project));
    const best = ranked[0];
    recipe[slot.id] = best && (!slot.optional || optionalStrategyRelevant(best, project)) ? best.strategy_id : '';
  });
  return recipe;
}

function recipeReason(slot: StrategySlot, strategy: Strategy | undefined, project: WritingProject) {
  if (!strategy) return '策略库中没有对应候选，由模型按创意补全';
  const matched = matchTerms(strategy, project);
  if (matched.length) return `创意命中：${matched.slice(0, 3).join('、')}`;
  const phase = strategySlots.find(item => item.id === slot)?.phase;
  return `${phase} · 当前候选 ${strategy.score} 分`;
}

function newShot(duration: number, index: number, total: number): Shot {
  const progress = (index + .5) / total;
  const stageIndex = storyStages.findIndex(([, end]) => progress <= end);
  return {
    id: `${Date.now()}-${index}-${Math.random().toString(16).slice(2)}`,
    duration, scene: `场景 ${String(stageIndex + 1).padStart(2, '0')}`, storyFunction: storyStages[Math.max(0, stageIndex)][0],
    shotSize: index === 0 ? '特写' : '中景', cameraMove: index === 0 ? '固定' : '缓推', visual: '', action: '',
    expression: '', speaker: '', dialogue: '', delivery: '', sound: '', strategyId: '', note: '', locked: false,
  };
}

function formatTime(seconds: number) {
  const safe = Math.max(0, Math.round(seconds));
  return `${String(Math.floor(safe / 60)).padStart(2, '0')}:${String(safe % 60).padStart(2, '0')}`;
}

function shotText(shot: Shot, index: number, start: number, end: number, strategies: Strategy[]) {
  const strategy = strategies.find(item => item.strategy_id === shot.strategyId);
  return [
    `镜头 ${String(index + 1).padStart(2, '0')}｜${formatTime(start)}–${formatTime(end)}｜${shot.duration} 秒`,
    `${shot.scene}｜${shot.storyFunction}｜${shot.shotSize} · ${shot.cameraMove}`,
    `画面：${shot.visual || '（待填写）'}`,
    `动作：${shot.action || '（待填写）'}`,
    `神情：${shot.expression || '（待填写）'}`,
    `台词：${shot.dialogue ? `${shot.speaker || '角色'}${shot.delivery ? `（${shot.delivery}）` : ''}：“${shot.dialogue}”` : '无'}`,
    `声音：${shot.sound || '（待填写）'}`,
    `策略：${strategy?.strategy_name || '未指定'}`,
    shot.note ? `备注：${shot.note}` : '',
  ].filter(Boolean).join('\n');
}

export default function Generation() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [account, setAccount] = useState<Account>();
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [projects, setProjects] = useState<WritingProject[]>([]);
  const [project, setProject] = useState<WritingProject>(blankProject);
  const [studioView, setStudioView] = useState<'brief' | 'story' | 'shots'>('brief');
  const [selectedId, setSelectedId] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [saveState, setSaveState] = useState('等待编辑');
  const [generationStatus, setGenerationStatus] = useState<GenerationStatus>();
  const [generating, setGenerating] = useState(false);
  const [generationPhase, setGenerationPhase] = useState(0);
  const [tuningStrategies, setTuningStrategies] = useState(false);
  const deletedProjectIds = useRef(new Set<string>());

  async function loadWorkspace(nextAccount: Account) {
    if (account && account.account_id !== nextAccount.account_id) upsertProject(account.account_id, project);
    setAccount(nextAccount);
    localStorage.setItem(ACTIVE_ACCOUNT_KEY, nextAccount.account_id);
    setStrategies([]);
    let availableProjects = readProjects(nextAccount.account_id);
    const preferredProject = localStorage.getItem(ACTIVE_PROJECT_PREFIX + nextAccount.account_id);
    const nextProject = availableProjects.find(item => item.projectId === preferredProject) || availableProjects[0];
    setProjects(availableProjects);
    setProject(nextProject);
    setSelectedId(nextProject.shots[0]?.id || '');
    setStudioView(nextProject.shots.length ? 'shots' : 'brief');
    setSaveState('已自动保存');
    try {
      availableProjects = await syncProjectsWithDatabase(nextAccount.account_id);
      const syncedProject = availableProjects.find(item => item.projectId === preferredProject) || availableProjects[0];
      setProjects(availableProjects);
      setProject(syncedProject);
      setSelectedId(syncedProject.shots[0]?.id || '');
      setStudioView(syncedProject.shots.length ? 'shots' : 'brief');
      setSaveState('已保存到数据库');
    } catch {
      setSaveState('数据库暂不可用 · 已保存在浏览器');
    }
    try {
      const library = (await api.get<StrategyLibrary>('/douyin/account-analysis/strategy-library', { params: { account_id: nextAccount.account_id } })).data;
      setStrategies(library.strategies);
    } catch (requestError: any) {
      setStrategies([]);
      if (requestError.response?.status !== 404) setError('无法读取当前账号的策略库');
    }
  }

  useEffect(() => {
    api.get<GenerationStatus>('/generation/status').then(response => setGenerationStatus(response.data)).catch(() => setGenerationStatus({ configured: false, model: 'deepseek-v4-pro' }));
    api.get<Account[]>('/douyin/accounts').then(response => {
      setAccounts(response.data);
      const preferred = localStorage.getItem(ACTIVE_ACCOUNT_KEY);
      const current = response.data.find(item => item.account_id === preferred) || response.data[0];
      if (current) loadWorkspace(current);
    }).catch(() => setError('无法读取抖音账号'));
  }, []);

  useEffect(() => {
    if (!strategies.length || project.strategyMode !== 'auto') return;
    setProject(current => ({ ...current, strategyRecipe: autoRecipe(current, strategies) }));
  }, [strategies, project.idea, project.genre, project.ending, project.strategyMode]);

  useEffect(() => {
    if (!account) return;
    if (deletedProjectIds.current.has(project.projectId)) return;
    setSaveState('正在保存…');
    const timer = window.setTimeout(() => {
      const saved = { ...project, updatedAt: new Date().toISOString() };
      const nextProjects = upsertProject(account.account_id, saved);
      localStorage.setItem(ACTIVE_PROJECT_PREFIX + account.account_id, saved.projectId);
      setProjects(nextProjects);
      saveProjectToDatabase(account.account_id, saved)
        .then(() => { if (!deletedProjectIds.current.has(saved.projectId)) setSaveState('已保存到数据库'); })
        .catch(() => { if (!deletedProjectIds.current.has(saved.projectId)) setSaveState('数据库保存失败 · 浏览器已有备份'); });
    }, 650);
    return () => window.clearTimeout(timer);
  }, [account?.account_id, project]);

  const timedShots = useMemo(() => {
    let cursor = 0;
    return project.shots.map(shot => {
      const item = { shot, start: cursor, end: cursor + shot.duration };
      cursor = item.end;
      return item;
    });
  }, [project.shots]);
  const selected = timedShots.find(item => item.shot.id === selectedId) || timedShots[0];
  const totalDuration = timedShots.at(-1)?.end || 0;
  const completed = project.shots.filter(shot => shot.visual.trim() && (shot.action.trim() || shot.expression.trim()) && (shot.dialogue.trim() || shot.sound.trim())).length;
  const overBudget = project.shots.filter(shot => shot.dialogue.replace(/\s/g, '').length > Math.floor(shot.duration * SPEECH_CHARS_PER_SECOND)).length;
  const activeStrategyIds = Object.values(project.strategyRecipe).filter(Boolean);
  const activeStrategies = strategies.filter(item => activeStrategyIds.includes(item.strategy_id));
  const beatOverview = storyStages.map(([name]) => {
    const shots = timedShots.filter(item => item.shot.storyFunction === name);
    return { name, shots, first: shots[0] };
  });

  function applyAutoRecipe() {
    setProject(current => ({ ...current, strategyMode: 'auto', strategyRecipe: autoRecipe(current, strategies) }));
    setTuningStrategies(false);
    setMessage(strategies.length ? '已根据创意重新匹配策略配方。' : '当前策略库为空，生成时将由模型根据创意补全。');
  }

  function setRecipeSlot(slot: StrategySlot, strategyId: string) {
    setProject(current => ({ ...current, strategyMode: 'manual', strategyRecipe: { ...current.strategyRecipe, [slot]: strategyId } }));
  }

  function cycleRecipeSlot(slot: StrategySlot) {
    const candidates = slotCandidates(slot, strategies).sort((a, b) => strategyMatchScore(b, project) - strategyMatchScore(a, project));
    if (candidates.length < 2) return setTuningStrategies(true);
    const currentIndex = candidates.findIndex(item => item.strategy_id === project.strategyRecipe[slot]);
    setRecipeSlot(slot, candidates[(currentIndex + 1) % candidates.length].strategy_id);
  }

  function buildTimeline() {
    const count = Math.ceil(project.targetDuration / project.shotLength);
    const shots = Array.from({ length: count }, (_, index) => {
      const remaining = project.targetDuration - index * project.shotLength;
      return newShot(Math.min(project.shotLength, remaining), index, count);
    });
    setProject(current => ({ ...current, shots }));
    setSelectedId(shots[0]?.id || '');
    setStudioView('shots');
    setMessage(`已建立 ${shots.length} 个空白时间块，没有生成虚构剧情。`);
  }

  async function generateTimeline() {
    setError('');
    setMessage('');
    if (!account) return setError('请先选择参考账号');
    if (project.idea.trim().length < 10) return setError('请先写清楚一句话创意，至少 10 个字');
    if (!generationStatus?.configured) return setError('DeepSeek 尚未配置。请双击项目根目录 configure-deepseek.bat，录入已更换的新密钥。');
    const hasWrittenContent = project.shots.some(shot => shot.visual.trim() || shot.dialogue.trim() || shot.action.trim());
    const lockedCount = project.shots.filter(shot => shot.locked).length;
    if (hasWrittenContent && !window.confirm(lockedCount
      ? `AI 会重写未锁定镜头，并保留当前 ${lockedCount} 个锁定镜头。是否继续？`
      : 'AI 会替换当前时间轴。系统已自动保存旧草稿，是否继续？')) return;
    setGenerating(true);
    setGenerationPhase(0);
    setMessage('正在整理故事逻辑，深度生成可能需要 1—2 分钟…');
    const phaseTimer = window.setInterval(() => setGenerationPhase(current => Math.min(current + 1, generationPhases.length - 1)), 22000);
    try {
      const response = (await api.post<GeneratedTimeline>('/generation/timeline', {
        account_id: account.account_id,
        title: project.title.trim() || '未命名文字项目',
        idea: project.idea.trim(),
        genre: project.genre,
        ending: project.ending,
        target_duration: project.targetDuration,
        shot_length: project.shotLength,
        strategies: activeStrategies,
      })).data;
      const generatedShots: Shot[] = response.shots.map((shot, index) => ({
        id: `${Date.now()}-${index}-${Math.random().toString(16).slice(2)}`,
        duration: shot.duration,
        scene: shot.scene,
        storyFunction: shot.story_function,
        shotSize: shot.shot_size,
        cameraMove: shot.camera_move,
        visual: shot.visual,
        action: shot.action,
        expression: shot.expression,
        speaker: shot.speaker,
        dialogue: shot.dialogue,
        delivery: shot.delivery,
        sound: shot.sound,
        strategyId: shot.strategy_id,
        note: shot.note,
        locked: false,
      }));
      const shots = generatedShots.map((shot, index) => project.shots[index]?.locked ? project.shots[index] : shot);
      const preservedLocked = shots.filter(shot => shot.locked).length;
      const nextProject: WritingProject = {
        ...project,
        title: response.title || project.title,
        synopsis: response.synopsis,
        characters: response.characters.map(item => ({ ...item, visualAnchor: item.visual_anchor })),
        shots,
      };
      setProject(nextProject);
      setSelectedId(shots[0]?.id || '');
      setStudioView('story');
      setMessage(`已生成 ${shots.length} 个镜头${preservedLocked ? `，保留 ${preservedLocked} 个锁定镜头` : ''} · ${response.model}${response.warnings.length ? ` · ${response.warnings.length} 项需人工检查` : ''}`);
    } catch (requestError: any) {
      const detail = requestError.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '生成失败，请确认网络和 DeepSeek 配置后重试。');
      setMessage('');
    } finally {
      window.clearInterval(phaseTimer);
      setGenerating(false);
    }
  }

  function updateShot(id: string, changes: Partial<Shot>) {
    setProject(current => ({ ...current, shots: current.shots.map(shot => shot.id === id ? { ...shot, ...changes } : shot) }));
  }

  function addShot() {
    const index = Math.max(0, project.shots.findIndex(shot => shot.id === selectedId) + 1);
    const shot = newShot(project.shotLength, index, project.shots.length + 1);
    const shots = [...project.shots];
    shots.splice(index, 0, shot);
    setProject(current => ({ ...current, shots }));
    setSelectedId(shot.id);
  }

  function moveShot(direction: -1 | 1) {
    const index = project.shots.findIndex(shot => shot.id === selectedId);
    const nextIndex = index + direction;
    if (index < 0 || nextIndex < 0 || nextIndex >= project.shots.length) return;
    const shots = [...project.shots];
    [shots[index], shots[nextIndex]] = [shots[nextIndex], shots[index]];
    setProject(current => ({ ...current, shots }));
  }

  function removeShot() {
    const index = project.shots.findIndex(shot => shot.id === selectedId);
    const shots = project.shots.filter(shot => shot.id !== selectedId);
    setProject(current => ({ ...current, shots }));
    setSelectedId(shots[Math.min(index, shots.length - 1)]?.id || '');
  }

  function switchProject(projectId: string) {
    if (!account) return;
    const currentProjects = upsertProject(account.account_id, project);
    const next = currentProjects.find(item => item.projectId === projectId);
    if (!next) return;
    setProjects(currentProjects);
    localStorage.setItem(ACTIVE_PROJECT_PREFIX + account.account_id, next.projectId);
    setProject(next);
    setSelectedId(next.shots[0]?.id || '');
    setStudioView(next.shots.length ? 'shots' : 'brief');
    setMessage('已切换项目');
    saveProjectToDatabase(account.account_id, project).catch(() => undefined);
  }

  async function createProject() {
    if (!account) return;
    const next = blankProject();
    const nextProjects = [next, ...upsertProject(account.account_id, project)];
    writeProjects(account.account_id, nextProjects);
    localStorage.setItem(ACTIVE_PROJECT_PREFIX + account.account_id, next.projectId);
    setProjects(nextProjects);
    setProject(next);
    setSelectedId('');
    setStudioView('brief');
    setMessage('已新建一个独立草稿');
    try {
      await saveProjectToDatabase(account.account_id, next);
      setSaveState('新项目已保存到数据库');
    } catch {
      setSaveState('新项目暂存在浏览器');
    }
  }

  async function deleteProject() {
    if (!account) return;
    const displayName = project.title.trim() || '未命名项目';
    if (!window.confirm(`确定删除“${displayName}”吗？\n\n这个项目的剧本、分镜和审核记录都会删除，不能撤销。`)) return;
    setError('');
    try {
      await api.delete(`/generation/projects/${encodeURIComponent(project.projectId)}`, { params: { account_id: account.account_id } });
      deletedProjectIds.current.add(project.projectId);
      let remaining = projects.filter(item => item.projectId !== project.projectId);
      if (!remaining.length) {
        const replacement = blankProject();
        await saveProjectToDatabase(account.account_id, replacement);
        remaining = [replacement];
      }
      writeProjects(account.account_id, remaining);
      localStorage.removeItem(`${REVIEW_PREFIX}${account.account_id}.${project.projectId}`);
      const next = remaining[0];
      localStorage.setItem(ACTIVE_PROJECT_PREFIX + account.account_id, next.projectId);
      setProjects(remaining);
      setProject(next);
      setSelectedId(next.shots[0]?.id || '');
      setStudioView(next.shots.length ? 'shots' : 'brief');
      setMessage(`“${displayName}”已从数据库删除`);
      setSaveState('已保存到数据库');
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || '删除失败，项目仍然保留。');
    }
  }

  function updateCharacter(index: number, changes: Partial<Character>) {
    setProject(current => ({
      ...current,
      characters: current.characters.map((character, characterIndex) => characterIndex === index ? { ...character, ...changes } : character),
    }));
  }

  function addCharacter() {
    setProject(current => ({
      ...current,
      characters: [...current.characters, { name: '新角色', identity: '', goal: '', personality: '', visualAnchor: '' }],
    }));
  }

  function removeCharacter(index: number) {
    setProject(current => ({ ...current, characters: current.characters.filter((_, characterIndex) => characterIndex !== index) }));
  }

  async function saveDraft() {
    if (!account) return;
    const saved = { ...project, updatedAt: new Date().toISOString() };
    const nextProjects = upsertProject(account.account_id, saved);
    localStorage.setItem(ACTIVE_PROJECT_PREFIX + account.account_id, saved.projectId);
    setProjects(nextProjects);
    setProject(saved);
    try {
      await saveProjectToDatabase(account.account_id, saved);
      setSaveState('已保存到数据库');
      setMessage(`已保存到数据库 · ${new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })}`);
    } catch {
      setSaveState('数据库保存失败 · 浏览器已有备份');
      setMessage('数据库暂不可用，当前修改仍保存在浏览器。');
    }
  }

  function fullText() {
    const chosen = strategySlots.map(slot => {
      const strategy = strategies.find(item => item.strategy_id === project.strategyRecipe[slot.id]);
      return strategy ? `${slot.label}：${strategy.strategy_name}` : '';
    }).filter(Boolean);
    return [
      `《${project.title}》`, `类型：${project.genre}`, `目标时长：${project.targetDuration} 秒`, `结尾：${project.ending}`,
      `一句话创意：${project.idea || '（待填写）'}`, `策略配方：${chosen.join('｜') || '未选择'}`, '',
      `故事梗概：${project.synopsis || '（待生成）'}`, '',
      '人物设定：', ...(project.characters.length ? project.characters.map(item => `${item.name}｜${item.identity}｜目标：${item.goal}｜性格：${item.personality}${item.visualAnchor ? `｜外观锚点：${item.visualAnchor}` : ''}`) : ['（待生成）']), '',
      ...timedShots.flatMap((item, index) => [shotText(item.shot, index, item.start, item.end, strategies), '']),
    ].join('\n');
  }

  async function copyText() {
    await navigator.clipboard.writeText(fullText());
    setMessage('完整文字分镜已复制');
  }

  function exportText() {
    const blob = new Blob([fullText()], { type: 'text/plain;charset=utf-8' });
    const href = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = href;
    anchor.download = `${project.title || '文字分镜'}.txt`;
    anchor.click();
    URL.revokeObjectURL(href);
    setMessage('TXT 已导出');
  }

  const selectedBudget = selected ? Math.max(1, Math.floor(selected.shot.duration * SPEECH_CHARS_PER_SECOND)) : 0;
  const selectedChars = selected?.shot.dialogue.replace(/\s/g, '').length || 0;

  return <section className="generation-studio">
    <header className="generation-intro">
      <div><p className="eyebrow">第三步 · 剧本生成及分镜生成</p><h1>原创文字分镜台</h1></div>
      <p>先确定故事，再逐镜写清动作、神情和台词。最终只输出可继续修改的文字。</p>
    </header>

    <div className="generation-toolbar panel">
      <label className="project-switch"><span>当前项目</span><select disabled={generating} value={project.projectId} onChange={event => switchProject(event.target.value)}>{projects.map(item => <option key={item.projectId} value={item.projectId}>{item.title || '未命名项目'}</option>)}</select></label>
      <div className="project-controls"><button disabled={generating} className="project-new" onClick={createProject}>＋ 新项目</button><button disabled={generating} className="project-delete" onClick={deleteProject} title="删除当前项目">删除项目</button></div>
      <label className="account-switch"><span>参考账号</span><select disabled={generating} value={account?.account_id || ''} onChange={event => { const next = accounts.find(item => item.account_id === event.target.value); if (next) loadWorkspace(next); }}>{accounts.map(item => <option key={item.account_id} value={item.account_id}>{item.account_name || item.douyin_id || item.account_id}</option>)}</select></label>
      <div className="generation-state"><i className={`generation-status ${generationStatus?.configured ? 'ready' : ''}`}>{generationStatus?.configured ? `${generationStatus.model} 已连接` : 'DeepSeek 未配置'}</i><small>{saveState}</small></div>
      <div className="generation-actions"><button className="ghost" onClick={saveDraft}>保存</button><button className="secondary" onClick={copyText} disabled={!project.shots.length}>复制全文</button><button onClick={exportText} disabled={!project.shots.length}>导出 TXT</button></div>
    </div>

    <nav className="studio-stage-nav" aria-label="文字创作步骤">
      <button className={`${studioView === 'brief' ? 'active' : ''} ${project.idea.trim().length >= 10 ? 'complete' : ''}`} onClick={() => setStudioView('brief')}><i>1</i><span><b>创意设定</b><small>{project.idea.trim().length >= 10 ? '创意已填写' : '先说清故事'}</small></span></button>
      <button className={`${studioView === 'story' ? 'active' : ''} ${project.synopsis.trim() || project.characters.length ? 'complete' : ''}`} onClick={() => setStudioView('story')}><i>2</i><span><b>故事底稿</b><small>{project.synopsis.trim() ? '梗概可编辑' : '检查人物与结构'}</small></span></button>
      <button className={`${studioView === 'shots' ? 'active' : ''} ${project.shots.length && completed === project.shots.length ? 'complete' : ''}`} onClick={() => setStudioView('shots')}><i>3</i><span><b>逐镜文字</b><small>{project.shots.length ? `${completed}/${project.shots.length} 镜完整` : '等待生成'}</small></span></button>
    </nav>

    {(message || error) && <div className="generation-feedback">{message && <p className="writing-message">{message}</p>}{error && <p className="error">{error}</p>}</div>}
    {generating && <div className="generation-progress-strip"><span>{generationPhases[generationPhase]}</span><div>{generationPhases.map((phase, index) => <i key={phase} className={index < generationPhase ? 'done' : index === generationPhase ? 'active' : ''}>{phase}</i>)}</div><b>{generationPhase + 1}/{generationPhases.length}</b></div>}

    <div className="studio-stage-body">
      {studioView === 'brief' && <div className="creative-stage">
        <div className="creative-core panel">
          <div className="creative-heading"><span>故事从一句话开始</span><h2>这次想讲什么？</h2><p>写清楚人物、困境和目标。参考账号只提供抽象策略，不会复制人物或情节。</p></div>
          <label className="project-title-field"><span>项目名称</span><input value={project.title} onChange={event => setProject(current => ({ ...current, title: event.target.value }))} /></label>
          <label className="creative-idea"><textarea value={project.idea} onChange={event => setProject(current => ({ ...current, idea: event.target.value }))} placeholder="例如：一个被家人隐瞒录取通知书的女孩，在离家前发现了真正原因。" /><small className={project.idea.trim().length >= 10 ? 'ready' : ''}>{project.idea.trim().length} 字 · 至少写 10 字</small></label>
          <div className="creative-options">
            <label><span>故事类型</span><select value={project.genre} onChange={event => setProject(current => ({ ...current, genre: event.target.value }))}>{['都市情感', '家庭亲情', '悬疑反转', '古风玄幻', '职场成长', '轻喜剧'].map(value => <option key={value}>{value}</option>)}</select></label>
            <label><span>目标时长</span><select value={project.targetDuration} onChange={event => setProject(current => ({ ...current, targetDuration: Number(event.target.value) }))}>{[30, 60, 90].map(value => <option key={value} value={value}>{value} 秒</option>)}</select></label>
            <label><span>单镜参考</span><select value={project.shotLength} onChange={event => setProject(current => ({ ...current, shotLength: Number(event.target.value) }))}>{[2, 3, 4, 5].map(value => <option key={value} value={value}>{value} 秒</option>)}</select></label>
            <label><span>结尾方向</span><select value={project.ending} onChange={event => setProject(current => ({ ...current, ending: event.target.value }))}>{['悬念结尾', '反转揭示', '情绪兑现', '事件收束'].map(value => <option key={value}>{value}</option>)}</select></label>
          </div>
        </div>

        <details className="strategy-fold panel">
          <summary><div><span>参考策略</span><b>{activeStrategies.length ? activeStrategies.map(item => item.strategy_name).join(' · ') : '由模型根据创意补全'}</b><small>{activeStrategies.length} 条生效 · 每个叙事位置只使用一条</small></div><em>展开调整</em></summary>
          <div className="strategy-composer">
            <div className="strategy-composer-head"><div><span>本次生成配方</span><small>策略按阶段生效，不会全部塞进每个镜头。</small></div><div><button className={project.strategyMode === 'auto' ? 'active' : ''} onClick={applyAutoRecipe}>智能匹配</button><button className={tuningStrategies ? 'active' : ''} onClick={() => setTuningStrategies(value => !value)}>手动调整</button></div></div>
            {strategies.length ? <>
              <div className="strategy-track">{strategySlots.filter(slot => !slot.optional).map(slot => {
                const strategy = strategies.find(item => item.strategy_id === project.strategyRecipe[slot.id]);
                const candidates = slotCandidates(slot.id, strategies);
                return <article key={slot.id} className={strategy ? '' : 'empty'}><span>{slot.label}</span><b>{strategy?.strategy_name || '由模型补全'}</b><small>{recipeReason(slot.id, strategy, project)}</small><button onClick={() => cycleRecipeSlot(slot.id)} disabled={!candidates.length}>{candidates.length > 1 ? '换一个' : candidates.length ? '唯一候选' : '暂无候选'}</button></article>;
              })}</div>
              <div className="strategy-modifiers"><span>可选修饰</span>{strategySlots.filter(slot => slot.optional).map(slot => {
                const strategy = strategies.find(item => item.strategy_id === project.strategyRecipe[slot.id]);
                return <button key={slot.id} onClick={() => cycleRecipeSlot(slot.id)}><small>{slot.label}</small><b>{strategy?.strategy_name || '不使用'}</b><i>{strategy ? slot.phase : '点击选择候选'}</i></button>;
              })}</div>
              {tuningStrategies && <div className="strategy-tuner"><div><b>手动调整配方</b><span>每个位置单选；题材和表达可以不使用。</span></div>{strategySlots.map(slot => {
                const candidates = slotCandidates(slot.id, strategies);
                return <fieldset key={slot.id}><legend>{slot.label}<small>{slot.phase}</small></legend>{slot.optional && <label className={!project.strategyRecipe[slot.id] ? 'selected' : ''}><input type="radio" name={`strategy-${slot.id}`} checked={!project.strategyRecipe[slot.id]} onChange={() => setRecipeSlot(slot.id, '')} /><span><b>不使用</b><small>让模型自行判断</small></span></label>}{candidates.map(strategy => <label key={strategy.strategy_id} className={project.strategyRecipe[slot.id] === strategy.strategy_id ? 'selected' : ''}><input type="radio" name={`strategy-${slot.id}`} checked={project.strategyRecipe[slot.id] === strategy.strategy_id} onChange={() => setRecipeSlot(slot.id, strategy.strategy_id)} /><span><b>{strategy.strategy_name}</b><small>{strategy.category} · {strategy.score} 分</small></span></label>)}{!candidates.length && <p>第二页还没有保存这个位置的策略。</p>}</fieldset>;
              })}</div>}
            </> : <div className="strategy-empty">策略库为空。先去<Link to="/analysis">第二页选择可复用策略</Link>，也可以直接生成原创故事。</div>}
          </div>
        </details>

        <div className={`generation-launch ${generationStatus?.configured ? '' : 'blocked'}`}><div><span>{generationStatus?.configured ? generating ? generationPhases[generationPhase] : '准备生成' : '生成服务未连接'}</span><b>{generationStatus?.configured ? generating ? '正在完成深度创作，请保持页面打开' : '生成故事底稿和逐镜文字' : '仍然可以先建立空白文字框架'}</b><small>{generationStatus?.configured ? generating ? '系统会依次整理逻辑、生成分镜、审稿并优化；不是卡住。' : '生成后先进入故事底稿，确认人物和逻辑，再编辑逐镜文字。' : '请运行 configure-deepseek.bat 配置密钥；密钥不会进入浏览器。'}</small></div><div><button className="ghost" onClick={buildTimeline} disabled={generating}>{project.shots.length ? '重建空白框架' : '只建空白框架'}</button><button onClick={generateTimeline} disabled={generating || !generationStatus?.configured || project.idea.trim().length < 10}>{generating ? generationPhases[generationPhase] : 'AI 生成第一版'}</button></div></div>
      </div>}

      {studioView === 'story' && <div className="story-stage">
        <div className="story-draft panel">
          <div className="stage-section-head"><div><span>STORY BIBLE</span><h2>故事底稿</h2><p>先把人物和故事逻辑改对，再进入逐镜编辑。</p></div><button onClick={() => setStudioView('shots')} disabled={!project.shots.length}>进入逐镜文字 →</button></div>
          <label className="synopsis-editor"><span>完整故事梗概</span><textarea value={project.synopsis} onChange={event => setProject(current => ({ ...current, synopsis: event.target.value }))} placeholder="写清楚故事如何开始、冲突如何升级、最后如何收束。" /></label>
          <div className="characters-heading"><div><b>人物设定</b><span>{project.characters.length} 人 · 姓名、关系和目标都可以修改</span></div><button className="text-btn" onClick={addCharacter}>＋ 添加人物</button></div>
          <div className="character-edit-list">{project.characters.map((character, index) => <article key={`${character.name}-${index}`}><div><span>角色 {String(index + 1).padStart(2, '0')}</span><button className="text-btn danger" onClick={() => removeCharacter(index)}>移除</button></div><label>姓名<input value={character.name} onChange={event => updateCharacter(index, { name: event.target.value })} /></label><label>身份与关系<input value={character.identity} onChange={event => updateCharacter(index, { identity: event.target.value })} placeholder="母亲、同事、陌生老人…" /></label><label>当前目标<input value={character.goal} onChange={event => updateCharacter(index, { goal: event.target.value })} /></label><label>性格与说话方式<input value={character.personality} onChange={event => updateCharacter(index, { personality: event.target.value })} /></label><label className="wide">外观识别点<input value={character.visualAnchor} onChange={event => updateCharacter(index, { visualAnchor: event.target.value })} /></label></article>)}</div>
          {!project.characters.length && <button className="character-empty" onClick={addCharacter}>还没有人物设定，添加第一个人物</button>}
        </div>
        <aside className="beat-sheet panel"><div><span>STORY BEATS</span><h2>八段叙事路线</h2><p>点击已有段落，直接进入对应镜头。</p></div>{beatOverview.map((beat, index) => <button key={beat.name} className={beat.shots.length ? 'filled' : ''} onClick={() => { if (beat.first) { setSelectedId(beat.first.shot.id); setStudioView('shots'); } }}><i>{String(index + 1).padStart(2, '0')}</i><span><b>{beat.name}</b><small>{beat.shots.length ? `${beat.shots.length} 镜 · ${beat.first?.shot.dialogue || beat.first?.shot.action || beat.first?.shot.visual || '等待填写'}` : '还没有对应镜头'}</small></span><em>{beat.shots.length || '—'}</em></button>)}</aside>
      </div>}

      {studioView === 'shots' && <div className="shots-stage">
        <div className="shot-overview-bar"><div><b>{project.shots.length}</b><span>镜头</span></div><div><b>{totalDuration}s</b><span>总时长 / 目标 {project.targetDuration}s</span></div><div><b>{completed}</b><span>完整镜头</span></div><div className={overBudget ? 'warn' : ''}><b>{overBudget}</b><span>台词超时</span></div><progress value={totalDuration} max={project.targetDuration} /></div>
        {!project.shots.length ? <div className="panel shots-empty"><b>还没有逐镜文字</b><p>先返回创意设定生成第一版，或建立空白时间框架。</p><div><button className="ghost" onClick={() => setStudioView('brief')}>返回创意设定</button><button onClick={buildTimeline}>建立空白框架</button></div></div> : <div className="writing-workbench">
          <div className="timeline-list panel">
            <div className="timeline-list-head"><span>时间</span><span>这一镜发生什么</span><span>状态</span></div>
            {timedShots.map((item, index) => {
              const ready = item.shot.visual.trim() && (item.shot.action.trim() || item.shot.expression.trim()) && (item.shot.dialogue.trim() || item.shot.sound.trim());
              const tooLong = item.shot.dialogue.replace(/\s/g, '').length > Math.floor(item.shot.duration * SPEECH_CHARS_PER_SECOND);
              return <button key={item.shot.id} className={`${selected?.shot.id === item.shot.id ? 'active' : ''} ${item.shot.locked ? 'locked' : ''}`} onClick={() => setSelectedId(item.shot.id)}><span className="timeline-code"><b>{formatTime(item.start)}–{formatTime(item.end)}</b><small>镜头 {String(index + 1).padStart(2, '0')} · {item.shot.duration}s</small></span><span className="timeline-purpose"><b>{item.shot.storyFunction}</b><small>{item.shot.action || item.shot.dialogue || item.shot.visual || '等待填写动作和台词'}</small></span><i className={tooLong ? 'over' : ready ? 'ready' : ''}>{tooLong ? '超时' : ready ? '完整' : item.shot.locked ? '锁定' : '空白'}</i></button>;
            })}
            <button className="timeline-add" onClick={addShot}>＋ 在当前镜头后增加一镜</button>
          </div>

          {selected && <div className="shot-editor panel">
            <div className="shot-editor-head"><div><span>{formatTime(selected.start)} → {formatTime(selected.end)} · {selected.shot.duration} 秒</span><h2>镜头 {String(timedShots.findIndex(item => item.shot.id === selected.shot.id) + 1).padStart(2, '0')}</h2><p>{selected.shot.scene} · {selected.shot.storyFunction}</p></div><div><button className="text-btn" onClick={() => moveShot(-1)}>上移</button><button className="text-btn" onClick={() => moveShot(1)}>下移</button><button className="text-btn danger" onClick={removeShot}>删除</button></div></div>

            <div className="shot-writing-flow">
              <label className="shot-writing-block"><span><i>画面</i><small>观众在这几秒能看见什么</small></span><textarea value={selected.shot.visual} onChange={event => updateShot(selected.shot.id, { visual: event.target.value })} placeholder="场景、人物位置和关键物品。" /></label>
              <div className="shot-motion-pair"><label className="shot-writing-block"><span><i>动作</i><small>具体发生了什么</small></span><textarea value={selected.shot.action} onChange={event => updateShot(selected.shot.id, { action: event.target.value })} placeholder="女孩捡起纸片，手指突然停住。" /></label><label className="shot-writing-block"><span><i>神情</i><small>表情、视线和反应</small></span><textarea value={selected.shot.expression} onChange={event => updateShot(selected.shot.id, { expression: event.target.value })} placeholder="瞳孔收紧，避开母亲视线。" /></label></div>
              <div className="dialogue-editor"><div><label>说话人<input value={selected.shot.speaker} onChange={event => updateShot(selected.shot.id, { speaker: event.target.value })} placeholder="角色名" /></label><label>语气<input value={selected.shot.delivery} onChange={event => updateShot(selected.shot.id, { delivery: event.target.value })} placeholder="短促、压着怒气" /></label></div><label className="editor-field"><span>台词 / 旁白</span><textarea value={selected.shot.dialogue} onChange={event => updateShot(selected.shot.id, { dialogue: event.target.value })} placeholder="没有台词可以留空。" /></label><p className={selectedChars > selectedBudget ? 'over' : ''}>当前 {selectedChars} 字 · 建议不超过 {selectedBudget} 字</p></div>
              <label className="shot-writing-block sound-block"><span><i>声音</i><small>环境音、动作音或 BGM 变化</small></span><textarea value={selected.shot.sound} onChange={event => updateShot(selected.shot.id, { sound: event.target.value })} placeholder="例如：门锁轻响，背景音乐突然停止。" /></label>
            </div>

            <details className="shot-advanced"><summary><div><b>镜头设置与创作备注</b><span>{selected.shot.shotSize} · {selected.shot.cameraMove}{selected.shot.locked ? ' · 已锁定' : ''}</span></div><em>展开设置</em></summary><div className="shot-basics"><label>时长<input type="number" min="1" max="10" value={selected.shot.duration} onChange={event => updateShot(selected.shot.id, { duration: Math.max(1, Math.min(10, Number(event.target.value) || 1)) })} /></label><label>场景<input value={selected.shot.scene} onChange={event => updateShot(selected.shot.id, { scene: event.target.value })} /></label><label>叙事作用<select value={selected.shot.storyFunction} onChange={event => updateShot(selected.shot.id, { storyFunction: event.target.value })}>{storyStages.map(([name]) => <option key={name}>{name}</option>)}</select></label><label>景别<select value={selected.shot.shotSize} onChange={event => updateShot(selected.shot.id, { shotSize: event.target.value })}>{['大特写', '特写', '近景', '中景', '全景', '远景'].map(value => <option key={value}>{value}</option>)}</select></label><label>运镜<select value={selected.shot.cameraMove} onChange={event => updateShot(selected.shot.id, { cameraMove: event.target.value })}>{['固定', '缓推', '快推', '拉远', '横移', '跟随', '摇镜'].map(value => <option key={value}>{value}</option>)}</select></label></div><div className="advanced-footer"><label className="editor-field"><span>创作备注</span><textarea value={selected.shot.note} onChange={event => updateShot(selected.shot.id, { note: event.target.value })} placeholder="连续性、道具或衔接要求。" /></label><div className="shot-footer"><label>调用策略<select value={selected.shot.strategyId} onChange={event => updateShot(selected.shot.id, { strategyId: event.target.value })}><option value="">不指定</option>{activeStrategies.map(strategy => <option key={strategy.strategy_id} value={strategy.strategy_id}>{strategy.strategy_name}</option>)}</select></label><label className="lock-shot"><input type="checkbox" checked={selected.shot.locked} onChange={event => updateShot(selected.shot.id, { locked: event.target.checked })} />重新生成时保留这一镜</label></div></div></details>
          </div>}
        </div>}
      </div>}
    </div>
  </section>;
}
