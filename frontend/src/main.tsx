import React, { useEffect, useMemo, useRef, useState } from 'react';
import ReactDOM from 'react-dom/client';
import './styles.css';

type Step = { id: string; title: string; detail: string };
type Character = { name: string; background: string; personality: string; role?: string };
type StoryPlan = {
  title?: string;
  core_premise?: string;
  chapter_count?: number;
  target_words?: number;
  overall_arc?: string[];
  chapter_targets?: ChapterTarget[];
};
type ChapterTarget = { chapter: number; phase?: string; goal?: string; summary?: string; beat?: string; word_count_target: number };
type ChapterPlan = { chapter?: number; phase?: string; goal?: string; word_count_target?: number };
type ChapterValidationItem = { chapter?: number; status?: string; reason?: string; word_count?: number; target_words?: number; prompt_echo?: boolean };
type ChapterResultItem = { chapter?: number; status?: string; reason?: string; word_count?: number; target_words?: number };
type OutlineItem = { chapter: number; goal?: string; phase?: string; word_count_target: number };
type StoryResponse = {
  session_id: string;
  title: string;
  current_step: string;
  story_plan: StoryPlan;
  current_chapter_plan?: ChapterPlan;
  outline: OutlineItem[];
  characters: Character[];
  lead_paragraph: string;
  final_story: string;
  humanized_story: string;
  reference_style_profile: string;
  current_retrieved_lore: string;
  rag_matches: Array<string | { text: string; purpose?: string; score?: number }>;
  node_name: string;
  node_status: string;
  interrupt_point: string;
  node_message: string;
  progress: Array<{ node_name: string; node_status: string; interrupt_point: string; node_message: string }>;
  chapter_stream: Array<{ chapter?: number; content?: string }>;
  chapter_plan_stream?: ChapterPlan[];
  chapter_validation?: ChapterValidationItem[];
  chapter_results?: ChapterResultItem[];
  resume_payload: Record<string, unknown>;
};

type StreamEvent = { type: string; payload: any };
type HistoryItem = { id: string; title: string; createdAt: string; storyText: string; chapterDisplay: Array<{ chapter?: number; content?: string }>; response: StoryResponse | null };
type ValidationSection = { label: string; value: boolean; reason?: string };
type ValidationBreakdown = { goal: ValidationSection; character: ValidationSection; progress: ValidationSection; wordCount: ValidationSection; echo: ValidationSection; summary: string };
type PlanBreakdown = { phase: ValidationSection; goal: ValidationSection; summary: ValidationSection; beat: ValidationSection; wordCount: ValidationSection; current: ValidationSection };
type DebugPanelItem = { label: string; value: string; json?: unknown };
const stringifyJson = (value: unknown) => {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
};
type SavedState = { sessionId: string; novelTitle: string; prompt: string; targetWords: number; isRagMode: boolean; referencePath: string; response: StoryResponse | null; logs: string[]; statusSummary: { agent?: string; node?: string; storyPlan?: string; chapterPlan?: string; chapterValidation?: string; chapterResults?: string }; storyText: string; chapterList: Array<{ chapter?: number; content?: string }>; chapterDisplay: Array<{ chapter?: number; content?: string }>; expandedChapters: Record<string, boolean>; currentChapter: number; copiedChapter: string; copiedStory: boolean; activeStep: string; history: HistoryItem[]; showHistoryPanel: boolean };

const steps: Step[] = [
  { id: 'plot', title: '1', detail: '输入剧情' },
  { id: 'character', title: '2', detail: '生成角色' },
  { id: 'lead', title: '3', detail: 'AI 生成导语' },
  { id: 'chapter', title: '4', detail: '创作小说' },
];
const API_BASE = 'http://localhost:8000';
const STORAGE_KEY = 'ai_lingbi_story_state_v2';

function splitParagraphs(text: string) { return text.replace(/\r/g, '').split(/\n{2,}|(?<=[。！？!?])\s*/).map((item) => item.trim()).filter(Boolean); }
function normalizeDisplayText(text: string) { return text.replace(/([“”])\n+([“”])/g, '$1$2').replace(/([。！？!?])\n+([“”])/g, '$1\n$2').replace(/\n+(?=[，。！？!?])/g, ''); }
function loadSavedState(): Partial<SavedState> { try { const raw = localStorage.getItem(STORAGE_KEY); return raw ? (JSON.parse(raw) as Partial<SavedState>) : {}; } catch { return {}; } }
function persistState(state: Partial<SavedState>) { try { localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); } catch { /* ignore */ } }

function App() {
  const saved = useMemo(() => loadSavedState(), []);
  const [sessionId, setSessionId] = useState(saved.sessionId || 'session-demo');
  const [novelTitle, setNovelTitle] = useState(saved.novelTitle || '重生');
  const [prompt, setPrompt] = useState(saved.prompt || '一场迟到的雨改变了所有人的选择');
  const [targetWords, setTargetWords] = useState(saved.targetWords || 12000);
  const [isRagMode, setIsRagMode] = useState(saved.isRagMode || false);
  const [referencePath, setReferencePath] = useState(saved.referencePath || '');
  const [referenceText, setReferenceText] = useState('');
  const [referenceFileName, setReferenceFileName] = useState('');
  const [response, setResponse] = useState<StoryResponse | null>(saved.response || null);
  const [planSnapshot, setPlanSnapshot] = useState<StoryResponse['story_plan'] | null>(saved.response?.story_plan || null);
  const [chapterResultsSnapshot, setChapterResultsSnapshot] = useState<StoryResponse['chapter_validation'] | StoryResponse['chapter_results'] | []>(saved.response?.chapter_validation || saved.response?.chapter_results || []);
  const [logs, setLogs] = useState<string[]>(saved.logs || ['等待开始']);
  const [statusSummary, setStatusSummary] = useState<SavedState['statusSummary']>(saved.statusSummary || {});
  const [storyText, setStoryText] = useState(saved.storyText || '');
  const [chapterList, setChapterList] = useState<Array<{ chapter?: number; content?: string }>>(saved.chapterList || []);
  const [chapterDisplay, setChapterDisplay] = useState<Array<{ chapter?: number; content?: string }>>(saved.chapterDisplay || []);
  const [expandedChapters, setExpandedChapters] = useState<Record<string, boolean>>(saved.expandedChapters || {});
  const [currentChapter, setCurrentChapter] = useState<number>(saved.currentChapter || 1);
  const [copiedChapter, setCopiedChapter] = useState<string>(saved.copiedChapter || '');
  const [copiedStory, setCopiedStory] = useState(saved.copiedStory || false);
  const [loading, setLoading] = useState(false);
  const [storyGenerating, setStoryGenerating] = useState(false);
  const [activeStep, setActiveStep] = useState<string>(saved.activeStep || 'plot');
  const [history, setHistory] = useState<HistoryItem[]>(saved.history || []);
  const [showHistoryPanel, setShowHistoryPanel] = useState(true);
  const [notice, setNotice] = useState<string>('');
  const [error, setError] = useState<string>('');
  const [showRagPanel, setShowRagPanel] = useState(false);
  const [leadDraft, setLeadDraft] = useState(saved.response?.lead_paragraph || '');
  const [chapterPlanLog, setChapterPlanLog] = useState<string>('');
  const [planHighlight, setPlanHighlight] = useState(false);
  const [validationHighlight, setValidationHighlight] = useState(false);
  const [expandedPlanChapters, setExpandedPlanChapters] = useState<Record<string, boolean>>({});
  const [showAllPlanSkeleton, setShowAllPlanSkeleton] = useState(false);
  const [showDebugPanel, setShowDebugPanel] = useState(false);
  const [expandedDebugKeys, setExpandedDebugKeys] = useState<Record<string, boolean>>({});
  const [copyFeedback, setCopyFeedback] = useState<string>('');
  const validationRef = useRef<HTMLElement | null>(null);
  const planRef = useRef<HTMLElement | null>(null);
  const hasStoryPlan = (value?: StoryPlan | null) => Boolean(value && (value.core_premise || value.chapter_count || value.chapter_targets?.length));


  useEffect(() => { persistState({ sessionId, novelTitle, prompt, targetWords, isRagMode, referencePath, response, logs, statusSummary, storyText, chapterList, chapterDisplay, expandedChapters, currentChapter, copiedChapter, copiedStory, activeStep, history, showHistoryPanel }); }, [sessionId, novelTitle, prompt, targetWords, isRagMode, referencePath, response, logs, statusSummary, storyText, chapterList, chapterDisplay, expandedChapters, currentChapter, copiedChapter, copiedStory, activeStep, history, showHistoryPanel]);
  useEffect(() => { if (hasStoryPlan(response?.story_plan)) setPlanSnapshot(response!.story_plan); if (response?.chapter_validation || response?.chapter_results) setChapterResultsSnapshot(response.chapter_validation || response.chapter_results || []); }, [response]);
  const completed = useMemo(() => { if (response?.humanized_story) return 4; if (response?.lead_paragraph) return 3; if (response?.characters?.length) return 2; if (response?.outline?.length) return 1; return 0; }, [response]);
  const plan = hasStoryPlan(response?.story_plan) ? response!.story_plan : hasStoryPlan(planSnapshot) ? planSnapshot : null;
  const currentChapterPlan = response?.current_chapter_plan || null;
  const chapterResults = response?.chapter_validation || response?.chapter_results || chapterResultsSnapshot || [];
  const derivedPlan = plan || (response?.outline?.length ? { core_premise: prompt, chapter_count: response.outline.length, target_words: targetWords, overall_arc: [] } : activeStep === 'chapter' ? { core_premise: prompt || '等待生成故事总纲', chapter_count: Math.max(1, Math.round(targetWords / 3000)), target_words: targetWords, overall_arc: [] } : null);
  const planVisible = Boolean(derivedPlan || currentChapterPlan || activeStep === 'chapter');
  const chapterTargets = (plan?.chapter_targets || response?.outline || []) as ChapterTarget[];
  const visibleChapterTargets = useMemo(() => {
    if (showAllPlanSkeleton || chapterTargets.length <= 3) return chapterTargets;
    const currentIndex = chapterTargets.findIndex((item) => item.chapter === currentChapter);
    if (currentIndex < 0) return chapterTargets.slice(0, 3);
    const start = Math.max(0, currentIndex - 1);
    const end = Math.min(chapterTargets.length, currentIndex + 2);
    const windowItems = chapterTargets.slice(start, end);
    return windowItems.length >= 3 || start === 0 ? windowItems : chapterTargets.slice(0, 3);
  }, [chapterTargets, currentChapter, showAllPlanSkeleton]);
  const validationVisible = chapterResults.length > 0 || activeStep === 'chapter';
  const completedChapterCount = chapterResults.filter((item) => item.status === 'completed').length;
  const failedChapters = chapterResults.filter((item) => item.status !== 'completed');
  const failedChapterCount = chapterResults.filter((item) => item.status !== 'completed').length;

  useEffect(() => {
    if (!sessionId) return;
    const es = new EventSource(`${API_BASE}/api/story/stream?session_id=${encodeURIComponent(sessionId)}`);
    es.onmessage = (event) => { try {
      const parsed = JSON.parse(event.data) as StreamEvent;
      if (parsed.type === 'agent_status' && parsed.payload.status) {
        setStatusField('agent', String(parsed.payload.status));
      }
      if (parsed.type === 'node_state' && parsed.payload?.node_message) {
        const message = `${parsed.payload.node_name}: ${parsed.payload.node_message}`;
        setStatusField('node', message);
        if (String(parsed.payload.node_status || '').includes('failed')) appendLog(message);
      }
      if (parsed.type === 'story_plan' && parsed.payload) {
        setPlanSnapshot(parsed.payload);
        setResponse((prev) => prev ? ({ ...prev, story_plan: parsed.payload, outline: parsed.payload.chapter_targets || prev.outline || [] }) : prev);
        appendLog(`故事总纲已生成：${parsed.payload.chapter_count || parsed.payload.chapter_targets?.length || 0} 章`);
        setStatusField('storyPlan', `总纲｜${String(parsed.payload.core_premise || parsed.payload.title || '等待补充剧情')}`);
        setPlanHighlight(true);
        window.setTimeout(() => setPlanHighlight(false), 900);
      }
      if (parsed.type === 'characters' && Array.isArray(parsed.payload)) {
        setResponse((prev) => prev ? ({ ...prev, characters: parsed.payload }) : prev);
        setStatusField('node', `character: received ${parsed.payload.length} characters`);
      }
      if (parsed.type === 'chapter_plan' && parsed.payload) {
        const chapter = Number(parsed.payload.chapter || 1);
        setCurrentChapter(chapter);
        appendLog(`第 ${chapter} 章计划已生成`);
        setChapterPlanLog(`第 ${chapter} 章计划已生成`);
        setResponse((prev) => prev ? ({ ...prev, current_chapter_plan: parsed.payload }) : prev);
        setPlanHighlight(true);
        window.setTimeout(() => setPlanHighlight(false), 900);
        setStatusField('chapterPlan', `第 ${chapter} 章｜${parsed.payload.phase || '进行中'}｜${parsed.payload.word_count_target ?? 0}字`);
      }
      if (parsed.type === 'chapter_plan_stream' && Array.isArray(parsed.payload)) {
        const latest = parsed.payload[parsed.payload.length - 1];
        if (latest) {
          setResponse((prev) => prev ? ({ ...prev, chapter_plan_stream: parsed.payload, current_chapter_plan: latest }) : prev);
        }
      }
      if (parsed.type === 'chapter_validation' && parsed.payload) {
        setChapterResultsSnapshot(parsed.payload);
        setValidationHighlight(true);
        window.setTimeout(() => setValidationHighlight(false), 900);
        setStatusField('chapterValidation', `章节校验 ${Array.isArray(parsed.payload) ? parsed.payload.length : 0} 条`);
      }
      if (parsed.type === 'chapter_results' && parsed.payload) {
        setChapterResultsSnapshot(parsed.payload);
        setValidationHighlight(true);
        window.setTimeout(() => setValidationHighlight(false), 900);
        setStatusField('chapterResults', `章节结果 ${Array.isArray(parsed.payload) ? parsed.payload.length : 0} 条`);
      }
      if (parsed.type === 'chapter_chunk' && parsed.payload?.content) {
        const chapter = Number(parsed.payload.chapter || 1);
        setCurrentChapter(chapter);
        appendLog(`第 ${chapter} 章正文已生成`);
        setChapterList((prev) => { const nextChunk = { chapter: parsed.payload.chapter, content: normalizeDisplayText(String(parsed.payload.content).trim()) }; if (!nextChunk.content) return prev; if (prev.some((item) => item.chapter === nextChunk.chapter && item.content === nextChunk.content)) return prev; return [...prev, nextChunk]; });
        setChapterDisplay((prev) => { const nextChunk = { chapter: parsed.payload.chapter, content: normalizeDisplayText(String(parsed.payload.content).trim()) }; if (!nextChunk.content) return prev; if (prev.some((item) => item.chapter === nextChunk.chapter && item.content === nextChunk.content)) return prev; return [...prev, nextChunk]; });
        setStoryText((prev) => { const chunk = normalizeDisplayText(String(parsed.payload.content).trim()); if (!chunk) return prev; if (prev.includes(chunk)) return prev; const next = prev ? `${prev}\n\n${chunk}` : chunk; return next.trim(); });
      }
      if (parsed.type === 'story_chunk_delta' && parsed.payload.content) { const content = String(parsed.payload.content).trim(); if (content) setStoryText(content); }
    } catch { /* ignore */ } };
    return () => es.close();
  }, [sessionId]);

  const flashNotice = (text: string) => { setNotice(text); window.setTimeout(() => setNotice(''), 1800); };
  const appendLog = (text: string) => setLogs((prev) => {
    const next = [...prev];
    const sameIndex = next.indexOf(text);
    if (sameIndex !== -1) next.splice(sameIndex, 1);
    next.push(text);
    return next.slice(-50);
  });
  const normalizeStatusText = (value: string) => value.replace(/\s+/g, ' ').trim();
  const buildValidationBreakdown = (item: ChapterValidationItem | ChapterResultItem, chapterPlan?: OutlineItem | ChapterTarget, characters: Character[] = []): ValidationBreakdown => {
    const reason = String(item?.reason || '');
    const wordCountOk = typeof item?.word_count !== 'number' || !item?.target_words || item.word_count >= item.target_words;
    const goalHit = !reason || !/目标|goal|章节目标覆盖度偏低/.test(reason);
    const characterHit = !reason || !/人物|角色|跑偏/.test(reason);
    const progressHit = !reason || !/推进|前文|一致性|相似度/.test(reason);
    const echoHit = !reason || !/回显|提示词|prompt/.test(reason);
    return {
      goal: { label: '目标', value: goalHit, reason: goalHit ? undefined : reason },
      character: { label: '人物', value: characterHit, reason: characterHit ? undefined : reason },
      progress: { label: '推进', value: progressHit, reason: progressHit ? undefined : reason },
      wordCount: { label: '字数', value: wordCountOk, reason: wordCountOk ? undefined : reason },
      echo: { label: '回显', value: echoHit, reason: echoHit ? undefined : reason },
      summary: reason || '校验通过',
    };
  };
  const buildPlanBreakdown = (item: ChapterTarget, isCurrent: boolean): PlanBreakdown => ({
    phase: { label: '阶段', value: Boolean(item.phase), reason: item.phase || '无阶段信息' },
    goal: { label: '目标', value: Boolean(item.goal), reason: item.goal || '无章节目标' },
    summary: { label: '摘要', value: Boolean(item.summary), reason: item.summary || '无章节摘要' },
    beat: { label: '节奏', value: Boolean(item.beat), reason: item.beat || '无节奏说明' },
    wordCount: { label: '字数', value: typeof item.word_count_target === 'number', reason: typeof item.word_count_target === 'number' ? `${item.word_count_target} 字` : '无字数目标' },
    current: { label: '当前', value: isCurrent, reason: isCurrent ? '当前章节' : '非当前章节' },
  });
  const debugFields: DebugPanelItem[] = [
    { label: 'session_id', value: String(response?.session_id || sessionId), json: response?.session_id || sessionId },
    { label: 'title', value: String(response?.title || novelTitle), json: response?.title || novelTitle },
    { label: 'current_step', value: String(response?.current_step || activeStep), json: response?.current_step || activeStep },
    { label: 'node_name', value: String(response?.node_name || ''), json: response?.node_name || '' },
    { label: 'node_status', value: String(response?.node_status || ''), json: response?.node_status || '' },
    { label: 'interrupt_point', value: String(response?.interrupt_point || ''), json: response?.interrupt_point || '' },
    { label: 'node_message', value: String(response?.node_message || ''), json: response?.node_message || '' },
    { label: 'story_plan.core_premise', value: String(plan?.core_premise || ''), json: plan?.core_premise || '' },
    { label: 'story_plan.chapter_count', value: String(plan?.chapter_count || 0), json: plan?.chapter_count || 0 },
    { label: 'story_plan.target_words', value: String(plan?.target_words || targetWords), json: plan?.target_words || targetWords },
    { label: 'current_chapter_plan', value: currentChapterPlan ? JSON.stringify(currentChapterPlan) : '', json: currentChapterPlan || null },
    { label: 'outline.length', value: String(response?.outline?.length || plan?.chapter_targets?.length || 0), json: response?.outline || plan?.chapter_targets || [] },
    { label: 'chapter_results.length', value: String(chapterResults.length), json: chapterResults },
    { label: 'chapter_validation.length', value: String(response?.chapter_validation?.length || 0), json: response?.chapter_validation || [] },
    { label: 'chapter_stream.length', value: String(response?.chapter_stream?.length || 0), json: response?.chapter_stream || [] },
    { label: 'characters.length', value: String(response?.characters?.length || 0), json: response?.characters || [] },
    { label: 'lead_paragraph.length', value: String(response?.lead_paragraph?.length || 0), json: response?.lead_paragraph || '' },
    { label: 'history_summary', value: String((response as any)?.history_summary || ''), json: (response as any)?.history_summary || '' },
  ];
  const copyDebugJson = async (value: unknown, label: string) => { await copyText(stringifyJson(value)); setCopyFeedback(`${label} 已复制 JSON`); window.setTimeout(() => setCopyFeedback(''), 1200); };
  const setStatusField = (key: keyof SavedState['statusSummary'], value: string) => setStatusSummary((prev) => {
    const nextValue = normalizeStatusText(value);
    const prevValue = normalizeStatusText(prev[key] || '');
    if (prevValue === nextValue) return prev;
    return { ...prev, [key]: nextValue };
  });
  const appendStatus = (text: string) => {
    if (text.startsWith('agent_status:')) {
      setStatusField('agent', text.replace('agent_status:', ''));
      return;
    }
    if (text.includes(':')) {
      const [key, ...rest] = text.split(':');
      const value = rest.join(':').trim();
      if (key === 'node') setStatusField('node', value);
      if (key === 'storyPlan') setStatusField('storyPlan', value);
      if (key === 'chapterPlan') setStatusField('chapterPlan', value);
      if (key === 'chapterValidation') setStatusField('chapterValidation', value);
      if (key === 'chapterResults') setStatusField('chapterResults', value);
    }
  };
  const post = async (path: string, body: Record<string, unknown>) => { setError(''); const res = await fetch(`${API_BASE}${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); if (!res.ok) { const text = await res.text(); setError(text); throw new Error(text); } return (await res.json()) as StoryResponse; };
  const getJson = async (path: string) => { setError(''); const res = await fetch(`${API_BASE}${path}`); if (!res.ok) { const text = await res.text(); setError(text); throw new Error(text); } return (await res.json()) as any; };
  const retryFailedChapters = async () => { if (!response || !failedChapters.length) return; setLoading(true); appendLog('开始补写失败章节'); try { const data = await post('/api/story/retry_failed_chapters', { session_id: sessionId, title: novelTitle }); setResponse(data); setPlanSnapshot(data.story_plan || planSnapshot || null); setChapterResultsSnapshot(data.chapter_validation || data.chapter_results || chapterResultsSnapshot || []); const revisedChapters = (data.chapter_stream || []).map((chunk) => ({ chapter: chunk.chapter, content: String(chunk.content || '').trim() })).filter((chunk) => Boolean(chunk.content)); setChapterList(revisedChapters); setChapterDisplay(revisedChapters); setStoryText(data.humanized_story || data.final_story || storyText); appendLog('失败章节补写完成'); flashNotice('失败章节补写完成'); } finally { setLoading(false); } };
  const restartStory = () => { if (response) { const item: HistoryItem = { id: `${Date.now()}-${response.session_id}`, title: response.title || novelTitle, createdAt: new Date().toLocaleString(), storyText: storyText || response.humanized_story || response.final_story || '', chapterDisplay, response }; setHistory((prev) => [item, ...prev]); } setSessionId(`session-${Date.now()}`); setResponse(null); setPlanSnapshot(null); setChapterResultsSnapshot([]); setLogs(['等待开始']); setStatusSummary({}); setChapterPlanLog(''); setPlanHighlight(false); setValidationHighlight(false); setExpandedPlanChapters({}); setStoryText(''); setChapterList([]); setChapterDisplay([]); setExpandedChapters({}); setCurrentChapter(1); setCopiedChapter(''); setCopiedStory(false); setActiveStep('plot'); setError(''); setPrompt(''); setTargetWords(12000); setIsRagMode(false); setReferencePath(''); setReferenceText(''); setReferenceFileName(''); setNovelTitle('新小说'); setLeadDraft(''); };
  const deleteHistory = (id: string) => setHistory((prev) => prev.filter((item) => item.id !== id));
  const updateCurrentCharacters = (nextCharacters: Character[]) => { if (!response) return; setResponse({ ...response, characters: nextCharacters }); };
  const updateCharacterField = (index: number, field: keyof Character, value: string) => { if (!response) return; const next = [...(response.characters || [])]; next[index] = { ...next[index], [field]: value } as Character; updateCurrentCharacters(next); };
  const buildSessionPayload = () => ({ session_id: sessionId, title: novelTitle, user_prompt: prompt, target_words: targetWords, is_rag_mode: isRagMode, reference_file_path: referencePath || null, reference_text: referenceText || null });

  const initStory = async () => { setLoading(true); try { const data = await post('/api/story/init', { session_id: sessionId, title: novelTitle, user_prompt: prompt, target_words: targetWords, is_rag_mode: isRagMode, reference_file_path: referencePath || null, reference_text: referenceText || null }); setResponse(data); setPlanSnapshot(data.story_plan || null); setChapterResultsSnapshot(data.chapter_validation || data.chapter_results || []); setLogs(['初始化完成']); setStoryText(data.humanized_story || data.final_story || ''); setLeadDraft(data.lead_paragraph || ''); setActiveStep('character'); flashNotice('剧情已保存，已进入角色生成'); } finally { setLoading(false); } };
  const generateCharacters = async () => { setLoading(true); appendLog('开始生成角色'); try { const data = await post('/api/story/generate_characters', buildSessionPayload()); setResponse(data); setPlanSnapshot(data.story_plan || planSnapshot || null); setChapterResultsSnapshot(data.chapter_validation || data.chapter_results || chapterResultsSnapshot || []); appendLog(`角色生成完成：${data.characters?.length || 0} 个`); setStatusField('node', `character: received ${data.characters?.length || 0} characters`); setActiveStep('character'); flashNotice('角色已生成'); } catch (err) { const message = err instanceof Error ? err.message : String(err); appendLog(`角色生成失败：${message}`); flashNotice('角色生成失败，请查看运行日志'); } finally { setLoading(false); } };
  const saveCharacters = async () => { if (!response) return; setLoading(true); try { const data = await post('/api/story/update_characters', { session_id: sessionId, title: novelTitle, characters: response.characters }); setResponse(data); setPlanSnapshot(data.story_plan || planSnapshot || null); setChapterResultsSnapshot(data.chapter_validation || data.chapter_results || chapterResultsSnapshot || []); setLogs((prev) => [...prev, '角色已保存']); flashNotice('角色保存成功'); } finally { setLoading(false); } };
  const generateLead = async () => { setLoading(true); setLogs((prev) => [...prev, '开始生成导语']); try { const data = await post('/api/story/generate_lead', buildSessionPayload()); setResponse(data); setPlanSnapshot(data.story_plan || planSnapshot || null); setChapterResultsSnapshot(data.chapter_validation || data.chapter_results || chapterResultsSnapshot || []); setLeadDraft(data.lead_paragraph || ''); setLogs((prev) => [...prev, '导语生成完成']); setActiveStep('lead'); flashNotice('导语已生成，请确认或继续微调'); } catch (err) { const message = err instanceof Error ? err.message : String(err); appendLog(`导语生成失败：${message}`); flashNotice('导语生成失败，请查看运行日志'); } finally { setLoading(false); } };
  const generateStory = async () => { setLoading(true); setStoryGenerating(true); setActiveStep('chapter'); appendLog('开始生成小说'); try { const data = await post('/api/story/generate', { session_id: sessionId, title: novelTitle, target_words: targetWords }); setResponse(data); setPlanSnapshot(data.story_plan || planSnapshot || null); setChapterResultsSnapshot(data.chapter_validation || data.chapter_results || chapterResultsSnapshot || []); const streamedChapters = (data.chapter_stream || []).map((chunk) => ({ chapter: chunk.chapter, content: String(chunk.content || '').trim() })).filter((chunk) => Boolean(chunk.content)); setChapterList(streamedChapters); setChapterDisplay(streamedChapters); const streamedBody = streamedChapters.map((chunk) => `第${chunk.chapter || ''}章\n${chunk.content}`).join('\n\n'); setStoryText(data.humanized_story || data.final_story || streamedBody || storyText); appendLog(`小说生成完成：${streamedChapters.length} 章`); flashNotice('小说生成完成'); try { const debug = await getJson(`/api/story/debug_state?session_id=${encodeURIComponent(sessionId)}`); console.log('debug_state', debug); } catch { /* ignore debug fetch */ } } catch (err) { const message = err instanceof Error ? err.message : String(err); appendLog(`小说生成失败：${message}`); flashNotice('小说生成失败，请查看运行日志'); } finally { setStoryGenerating(false); setLoading(false); } };

  const copyText = async (text: string) => { try { await navigator.clipboard.writeText(text); } catch { const textarea = document.createElement('textarea'); textarea.value = text; document.body.appendChild(textarea); textarea.select(); document.execCommand('copy'); document.body.removeChild(textarea); } };
  const [expandedDebugJson, setExpandedDebugJson] = useState<Record<string, boolean>>({});
  const toggleDebugJson = (label: string) => setExpandedDebugJson((prev) => ({ ...prev, [label]: !prev[label] }));
  const formatJson = (value: unknown) => JSON.stringify(value, null, 2);
  const copyChapter = async (chapterNo: string, content?: string) => { const text = content?.trim() || ''; if (!text) return; await copyText(text); setCopiedChapter(chapterNo); setTimeout(() => setCopiedChapter(''), 1200); };
  const copyStory = async () => { const text = storyText.trim() || chapterDisplay.map((chunk) => `第${chunk.chapter || ''}章\n${chunk.content || ''}`).join('\n\n').trim(); if (!text) return; await copyText(text); setCopiedStory(true); setTimeout(() => setCopiedStory(false), 1200); };
  const resume = async () => { if (!response) return; setLoading(true); setLogs((prev) => [...prev, '确认导语，继续下一步']); const content = leadDraft.trim() || response.lead_paragraph || ''; try { const data = await post('/api/story/resume', { session_id: sessionId, title: novelTitle, node_name: response.node_name, interrupt_point: response.interrupt_point, action: 'accept', content }); setResponse(data); setLeadDraft(data.lead_paragraph || content); setStoryText(data.humanized_story || data.final_story || storyText); setActiveStep(data.current_step || 'chapter'); setLogs((prev) => [...prev, '导语已确认']); flashNotice('导语已确认，进入下一步'); } finally { setLoading(false); } };
  const stepMeta = (stepId: string) => ({ plot: { title: '第一步：输入剧情', desc: '请输入小说题目、创意、核心冲突和故事方向。' }, character: { title: '第二步：生成角色', desc: '根据题目与剧情自动生成人物卡，并可手动调整。' }, lead: { title: '第三步：生成导语', desc: '生成能吸住读者的开篇导语。' }, chapter: { title: '第四步：创作小说', desc: '逐章创作、审阅并做人味化修订。' } }[stepId] || { title: '第一步：输入剧情', desc: '请输入小说题目、创意、核心冲突和故事方向。' });

  return (
    <div className="app-layout">
      {showHistoryPanel ? (
        <aside className="history-sidebar">
          <div className="history-head"><div><h2>历史小说</h2><p>保留你之前生成的内容</p></div><button className="btn ghost small-btn" onClick={() => setShowHistoryPanel(false)}>收起</button></div>
          <div className="history-head-actions"><button className="btn primary small-btn" onClick={restartStory}>重新写一本</button></div>
          <div className="stack history-list">{history.length ? history.map((item) => (<article key={item.id} className="mini-card history-card"><div className="history-card-head"><strong>{item.title}</strong><span>{item.createdAt}</span></div><p>{item.storyText ? item.storyText.slice(0, 140) : '暂无正文'}</p><div className="button-row"><button className="btn ghost small-btn" onClick={() => { setSessionId(item.response?.session_id || sessionId); setNovelTitle(item.title); setResponse(item.response); setPlanSnapshot(item.response?.story_plan || null); setChapterResultsSnapshot(item.response?.chapter_validation || item.response?.chapter_results || []); setStatusSummary({}); setChapterPlanLog(''); setPlanHighlight(false); setValidationHighlight(false); setExpandedPlanChapters({}); setStoryText(item.storyText); setChapterDisplay(item.chapterDisplay); setChapterList(item.chapterDisplay); setActiveStep('chapter'); setLogs(['已载入历史小说']); }}>查看</button><button className="btn ghost small-btn" onClick={() => deleteHistory(item.id)}>删除</button></div></article>)) : <p className="empty">暂无历史小说。</p>}</div>
        </aside>
      ) : null}
      <div className="main-area">
        <header className="topbar"><div className="topbar-left"><div className="brand">novel-agent</div><nav className="topnav"><span className="nav-item active">短篇小说</span><span className="nav-item">小小说续写</span><span className="nav-item">角色起名</span><span className="nav-item">小说拆书</span></nav></div><div className="topbar-actions"><button className="btn ghost small-btn" onClick={() => setShowHistoryPanel((prev) => !prev)}>{showHistoryPanel ? '隐藏历史' : '显示历史'}</button><span className="pill">免费版</span><span className="pill muted">{sessionId}</span></div></header>

        <main className="page-grid">
          <section className="overview card-lg">
            <div className="overview-head">
              <div>
                <div className="crumb">短篇小说 / {novelTitle || '重生'}</div>
                <input className="novel-title-input" value={novelTitle} onChange={(e) => setNovelTitle(e.target.value)} />
                <div className="tags"><span>短篇小说</span><span>都市</span><span>英文</span></div>
              </div>
              <div className="status-box"><span className="status-pill">已完成</span><span>{targetWords.toLocaleString()} 字</span></div>
            </div>
            <div className="stepper">
              {steps.map((step, idx) => {
                const done = idx < completed;
                const active = step.id === activeStep;
                return (
                  <React.Fragment key={step.id}>
                    <button className={`step-node ${done ? 'done' : ''} ${active ? 'active' : ''}`} onClick={() => setActiveStep(step.id)} disabled={loading}>
                      {done ? '✓' : step.title}
                    </button>
                    {idx < steps.length - 1 && <div className={`step-line ${idx < completed ? 'done' : ''}`} />}
                  </React.Fragment>
                );
              })}
            </div>
          </section>
          {notice ? <div className="notice-bar">{notice}</div> : null}

          <section className="section-card card-lg">
            <div className="section-head"><h2>{stepMeta(activeStep).title}</h2><span className="status-pill small">{response?.node_status || '待操作'}</span></div>
            {response?.rag_matches?.length ? <p className="hint">本步骤命中 {response.rag_matches.length} 段参考内容。</p> : null}
            <p className="section-desc">{stepMeta(activeStep).desc}</p>
            {activeStep === 'plot' && <div className="step-panel"><label className="field-label">请描述您的故事剧情 *</label><textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder="核心冲突、人物、转折、结局" /><p className="hint">剧情描述越详细，生成的小说越贴合预期</p><label className="field-label">RAG 参考</label><div className="button-row"><label className="radio-card checked" style={{ cursor: 'pointer' }}><input type="checkbox" checked={isRagMode} onChange={(e) => setIsRagMode(e.target.checked)} /><span>启用 RAG 参考</span></label></div>{isRagMode ? <div className="step-panel"><div><label className="field-label">选择参考文件</label><input type="file" accept=".txt,.md,.markdown,.json,.pdf" onChange={(e) => { const file = e.target.files?.[0]; if (!file) return; setReferenceFileName(file.name); setReferencePath(file.name); const reader = new FileReader(); reader.onload = () => setReferenceText(String(reader.result || '')); reader.readAsText(file); }} /><p className="hint">已选择：{referenceFileName || '未选择文件'}</p></div></div> : null}<label className="field-label">期望字数</label><div className="target-words-row"><input className="target-words-input" type="number" min={1000} step={500} value={targetWords} onChange={(e) => setTargetWords(Number(e.target.value) || 0)} /><span className="hint">可直接输入你想要的字数</span></div><div className="radio-row">{[8000, 10000, 12000, 14000].map((n) => (<label key={n} className={`radio-card ${targetWords === n ? 'checked' : ''}`}><input type="radio" checked={targetWords === n} onChange={() => setTargetWords(n)} /><span>{n.toLocaleString()} 字</span></label>))}</div><div className="button-row"><button className="btn primary" disabled={loading} onClick={() => void initStory()}>保存剧情，进入下一步</button></div></div>}
            {activeStep === 'character' && <div className="step-panel split"><div><label className="field-label">当前题目</label><div className="read-box">{novelTitle}</div></div><div><label className="field-label">当前剧情</label><div className="read-box">{prompt}</div></div><div><label className="field-label">已选角色</label><div className="read-box">{response?.characters?.length ? `${response.characters.length} 个角色` : '未选择角色'}</div></div><div className="button-row"><button className="btn primary" disabled={loading} onClick={() => void generateCharacters()}>{loading ? '生成中...' : 'AI 生成角色'}</button><button className="btn" disabled={loading} onClick={() => setActiveStep('lead')}>进入导语</button></div></div>}
            {activeStep === 'lead' && <div className="step-panel split"><div><label className="field-label">当前题目</label><div className="read-box">{novelTitle}</div></div><div><label className="field-label">当前剧情</label><div className="read-box">{prompt || '暂无剧情'}</div></div><div><label className="field-label">已选角色</label><div className="read-box">{response?.characters?.length ? `${response.characters.length} 个角色` : '未选择角色'}</div></div><div><label className="field-label">AI 导语</label><textarea value={leadDraft} onChange={(e) => setLeadDraft(e.target.value)} placeholder="点击生成后在这里查看和微调" /></div><div className="button-row"><button className="btn primary" disabled={loading} onClick={() => void generateLead()}>{loading ? '生成中...' : 'AI 生成导语'}</button><button className="btn" disabled={loading || !leadDraft.trim()} onClick={() => void resume()}>确认并继续</button><button className="btn" disabled={loading} onClick={() => { setLeadDraft(''); void generateLead(); }}>重新生成</button></div></div>}
            {activeStep === 'chapter' && <div className="step-panel split"><div><label className="field-label">当前题目</label><div className="read-box">{novelTitle}</div></div><div><label className="field-label">目标字数</label><div className="read-box">{targetWords.toLocaleString()} 字</div></div><div><label className="field-label">已选角色</label><div className="read-box">{response?.characters?.length ? `${response.characters.length} 个角色` : '未选择角色'}</div></div><div className="button-row"><button className="btn primary" disabled={storyGenerating} onClick={() => void generateStory()}>{storyGenerating ? '生成中...' : '生成小说'}</button></div></div>}
          </section>

          <section className="lower-grid">
            <section className="card-lg panel characters-panel">
              <div className="section-head"><h2>生成角色</h2><span>{response?.characters?.length ?? 0} 个</span></div>
              <div className="stack">
                {response?.characters?.length ? response.characters.map((character, index) => (
                  <article key={character.name || index} className="mini-card character-edit-card">
                    <div className="character-grid">
                      <div><label className="field-label">姓名</label><input value={character.name || ''} onChange={(e) => updateCharacterField(index, 'name', e.target.value)} /></div>
                      <div><label className="field-label">身份 / 角色</label><input value={character.role || ''} onChange={(e) => updateCharacterField(index, 'role', e.target.value)} /></div>
                      <div><label className="field-label">背景</label><textarea value={character.background || ''} onChange={(e) => updateCharacterField(index, 'background', e.target.value)} /></div>
                      <div><label className="field-label">性格</label><textarea value={character.personality || ''} onChange={(e) => updateCharacterField(index, 'personality', e.target.value)} /></div>
                    </div>
                  </article>
                )) : <p className="empty">等待生成角色。</p>}
              </div>
              <div className="button-row"><button className="btn primary" disabled={loading || !response?.characters?.length} onClick={() => void saveCharacters()}>保存角色</button><button className="btn" disabled={loading} onClick={() => { const next = [...(response?.characters || []), { name: `角色${(response?.characters?.length || 0) + 1}`, role: '新增角色', background: '', personality: '' }]; setResponse((prev) => prev ? ({ ...prev, characters: next }) : prev); }}>新增角色</button><button className="btn" disabled={loading} onClick={() => void generateCharacters()}>重新生成角色</button></div>
            </section>

            <section className="card-lg panel story-panel">
              <div className="section-head"><h2>小说正文</h2><span>实时追加章节</span></div>
              <div className="story-box"><div className="story-lead"><label>导语</label><p>{response?.lead_paragraph || '等待生成导语。'}</p></div><div className="story-body"><div className="section-head inline-head"><label>正文</label><button className="btn ghost small-btn" disabled={loading} onClick={() => void copyStory()}>{copiedStory ? '已复制' : '复制正文'}</button></div><div className="stack">{chapterDisplay.length ? chapterDisplay.map((chunk, index) => { const chapterNo = chunk.chapter || index + 1; const key = String(chapterNo); const expanded = expandedChapters[key] ?? true; const active = currentChapter === chapterNo; const paragraphs = splitParagraphs(chunk.content || ''); return (<article key={`${chapterNo}-${index}`} className={`mini-card chapter-card ${active ? 'active' : ''}`}><div className="chapter-title-row"><button className="chapter-toggle-btn" onClick={() => setExpandedChapters((prev) => ({ ...prev, [key]: !expanded }))}><span className="chapter-gradient" /><strong>第 {chapterNo} 章</strong><span className="chapter-toggle">{expanded ? '收起' : '展开'}</span></button><button className="btn ghost small-btn" disabled={loading} onClick={() => void copyChapter(key, chunk.content)}>{copiedChapter === key ? '已复制' : '复制章节'}</button></div>{expanded ? <div className="chapter-content">{paragraphs.length ? paragraphs.map((paragraph, pIndex) => <p key={`${key}-p-${pIndex}`}>{paragraph}</p>) : <p>{chunk.content}</p>}</div> : null}</article>); }) : <pre>{storyText || '等待生成正文。'}</pre>}</div></div></div></section>
          </section>

          <section className="card-lg panel status-panel">
            <div className="section-head"><h2>状态</h2><span>{statusSummary.node || response?.node_message || '空闲'}</span></div>
            <div className="stack status-summary-grid">
              {statusSummary.agent ? <article className="mini-card status-summary-card"><strong>Agent</strong><p>{statusSummary.agent}</p></article> : null}
              {statusSummary.node ? <article className="mini-card status-summary-card"><strong>Node</strong><p>{statusSummary.node}</p></article> : null}
              {statusSummary.storyPlan ? <article className="mini-card status-summary-card"><strong>故事计划</strong><p>{statusSummary.storyPlan}</p></article> : null}
              {statusSummary.chapterPlan ? <article className="mini-card status-summary-card"><strong>章节计划</strong><p>{statusSummary.chapterPlan}</p></article> : null}
              {statusSummary.chapterValidation ? <article className="mini-card status-summary-card"><strong>章节校验</strong><p>{statusSummary.chapterValidation}</p></article> : null}
              {statusSummary.chapterResults ? <article className="mini-card status-summary-card"><strong>章节结果</strong><p>{statusSummary.chapterResults}</p></article> : null}
            </div>
          </section>
          <section className="card-lg panel log-panel"><div className="section-head"><h2>运行日志</h2><span>人类可读</span></div><section>{error ? <p className="hint">{error}</p> : null}<ol className="log-list">{logs.slice(-20).map((item, index) => (<li key={`${item}-${index}`}>{item}</li>))}</ol></section></section>
          <section className="card-lg panel rag-panel">
            <div className="section-head">
              <h2>RAG 检索结果</h2>
              <button className="btn ghost small-btn" onClick={() => setShowRagPanel((prev) => !prev)}>{showRagPanel ? '收起' : '展开'}</button>
            </div>
            {showRagPanel ? (
              <div className="stack">
                {(response?.rag_matches?.length ? response.rag_matches : []).length ? (response?.rag_matches || []).map((chunk, idx) => {
                  const text = typeof chunk === 'string' ? chunk : chunk.text;
                  const purpose = typeof chunk === 'string' ? '' : chunk.purpose || '';
                  const score = typeof chunk === 'string' ? '' : typeof chunk.score === 'number' ? chunk.score.toFixed(2) : '';
                  return (
                    <article key={`${idx}-${text.slice(0, 12)}`} className="mini-card">
                      <p>{text}</p>
                      <div className="button-row">
                        <span className="pill">命中片段 {idx + 1}</span>
                        {purpose ? <span className="pill muted">{purpose}</span> : null}
                        {score ? <span className="pill muted">分数 {score}</span> : null}
                      </div>
                    </article>
                  );
                }) : <p className="empty">暂无检索结果。请先启用 RAG 并生成内容。</p>}
              </div>
            ) : <p className="hint">展开后查看本次命中的参考片段。</p>}
          </section>

          <section className="card-lg panel debug-panel">
            <div className="section-head">
              <h2>调试状态</h2>
              <span>{copyFeedback || '真实字段'}</span>
              <button className="btn ghost small-btn" onClick={() => setShowDebugPanel((prev) => !prev)}>{showDebugPanel ? '收起' : '展开'}</button>
            </div>
            {showDebugPanel ? (
              <div className="stack">
                {debugFields.map((item) => {
                  const expanded = expandedDebugKeys[item.label] ?? false;
                  return (
                    <article key={item.label} className="mini-card debug-field-card">
                      <div className="button-row">
                        <strong>{item.label}</strong>
                        <button className="btn ghost small-btn" onClick={() => void copyDebugJson(item.json ?? item.value, item.label)}>复制 JSON</button>
                        <button className="btn ghost small-btn" onClick={() => setExpandedDebugKeys((prev) => ({ ...prev, [item.label]: !expanded }))}>{expanded ? '收起原始对象' : '查看原始对象'}</button>
                      </div>
                      <p>{item.value || '—'}</p>
                      {expanded ? <pre className="debug-json-block">{stringifyJson(item.json ?? item.value)}</pre> : null}
                    </article>
                  );
                })}
              </div>
            ) : <p className="hint">展开后查看真实字段。</p>}
          </section>

          <section ref={planRef} className={`card-lg panel plan-panel ${planHighlight ? 'pulse-highlight' : ''}`}>
            <div className="section-head">
              <h2>故事计划</h2>
              <span>{plan?.chapter_count ?? 0} 章</span>
            </div>
            {planVisible ? (
              <div className="stack">
                {plan ? (
                  <article className="mini-card plan-summary-card">
                    <div className="button-row">
                      <span className="pill">总字数 {plan.target_words ?? targetWords}</span>
                      <span className="pill muted">章节 {plan.chapter_count ?? 0}</span>
                      <button className="btn ghost small-btn" onClick={() => void copyDebugJson(plan, 'story_plan')}>复制 JSON</button>
                    </div>
                    <p className="hint plan-summary-text">{plan.core_premise || '暂无故事总纲。'}</p>
                    <div className="stack plan-arc-list">
                      {(plan.overall_arc || []).map((arcItem, index) => <p key={`${arcItem}-${index}`} className="hint">{index + 1}. {arcItem}</p>)}
                    </div>
                  </article>
                ) : null}
                {currentChapterPlan ? (
                  <article className={`mini-card chapter-plan-sticky ${planHighlight ? 'pulse-highlight' : ''}`}>
                    <div className="button-row">
                      <strong>当前章节详细计划</strong>
                      <span className="pill muted">第 {currentChapterPlan.chapter ?? currentChapter} 章</span>
                      <span className={`pill ${currentChapterPlan.phase === '开篇' ? '' : 'muted'}`}>{currentChapterPlan.phase || '进行中'}</span>
                    </div>
                    <p>{currentChapterPlan.goal || '等待生成当前章节计划。'}</p>
                    <div className="button-row">
                      <span className="pill">约 {currentChapterPlan.word_count_target ?? 0} 字</span>
                      <span className="pill muted">{response?.node_status || '待生成'}</span>
                    </div>
                    {chapterPlanLog ? <p className="hint">{chapterPlanLog}</p> : null}
                  </article>
                ) : <p className="hint">生成小说时会根据前文记忆逐章生成当前章节详细计划。</p>}
                {chapterTargets.length ? (
                  <article className="mini-card">
                    <div className="button-row">
                      <strong>章节骨架</strong>
                      <span className="pill muted">{chapterTargets.length} 章</span>
                      {chapterTargets.length > visibleChapterTargets.length ? <button className="btn ghost small-btn" onClick={() => setShowAllPlanSkeleton((prev) => !prev)}>{showAllPlanSkeleton ? '收起骨架' : '查看全部'}</button> : null}
                    </div>
                    <p className="hint">{showAllPlanSkeleton ? '正在显示完整章节骨架。' : '默认只显示当前章附近的少量骨架。'}</p>
                    <div className="stack">
                      {visibleChapterTargets.map((item) => {
                        const chapterKey = String(item.chapter);
                        const expanded = expandedPlanChapters[chapterKey] ?? false;
                        const isCurrent = currentChapter === item.chapter;
                        const breakdown = buildPlanBreakdown(item, isCurrent);
                        const expandedRaw = expandedDebugKeys[`chapter-plan-${chapterKey}`] ?? false;
                        return (
                          <article key={item.chapter} className={`mini-card chapter-target-card ${isCurrent ? 'active' : ''}`}>
                            <div className="button-row">
                              <button className="chapter-toggle-btn" onClick={() => setExpandedPlanChapters((prev) => ({ ...prev, [chapterKey]: !expanded }))}>
                                <span className="chapter-gradient" />
                                <strong>第 {item.chapter} 章</strong>
                                <span className="chapter-toggle">{expanded ? '收起' : '展开'}</span>
                              </button>
                              <span className={`pill ${isCurrent ? '' : 'muted'}`}>{isCurrent ? '当前动态计划' : '骨架'}</span>
                              <button className="btn ghost small-btn" onClick={() => void copyDebugJson(item, `chapter-plan-${chapterKey}`)}>复制 JSON</button>
                              <button className="btn ghost small-btn" onClick={() => setExpandedDebugKeys((prev) => ({ ...prev, [`chapter-plan-${chapterKey}`]: !expandedRaw }))}>{expandedRaw ? '收起原始对象' : '查看原始对象'}</button>
                            </div>
                            <div className="button-row">
                              <span className={`pill ${breakdown.phase.value ? '' : 'muted'}`}>阶段</span>
                              <span className={`pill ${breakdown.goal.value ? '' : 'muted'}`}>目标</span>
                              <span className={`pill ${breakdown.summary.value ? '' : 'muted'}`}>摘要</span>
                              <span className={`pill ${breakdown.beat.value ? '' : 'muted'}`}>节奏</span>
                              <span className={`pill ${breakdown.wordCount.value ? '' : 'muted'}`}>字数</span>
                              <span className={`pill ${breakdown.current.value ? '' : 'muted'}`}>当前</span>
                            </div>
                            {expanded ? (
                              <div className="chapter-content">
                                <p>{item.goal || item.summary || item.beat || '等待生成章节计划。'}</p>
                                {item.summary ? <p className="hint">摘要：{item.summary}</p> : null}
                                {item.beat ? <p className="hint">节奏：{item.beat}</p> : null}
                                <p className="hint">{breakdown.phase.reason}</p>
                                <p className="hint">{breakdown.wordCount.reason}</p>
                              </div>
                            ) : null}
                            {expandedRaw ? <pre className="debug-json-block">{stringifyJson(item)}</pre> : null}
                          </article>
                        );
                      })}
                    </div>
                  </article>
                ) : null}
              </div>
            ) : <p className="empty">点击“生成小说”后查看故事计划。</p>}
          </section>

          <section ref={validationRef} className={`card-lg panel validation-panel ${validationHighlight ? 'pulse-highlight' : ''}`}>
            <div className="section-head">
              <h2>章节校验</h2>
              <span>{completedChapterCount}/{chapterResults.length || plan?.chapter_count || 0} 章</span>
            </div>
            {validationVisible ? (
              <div className="stack">
                {chapterResults.map((item, idx) => {
                  const chapterNo = item.chapter ?? idx + 1;
                  const breakdown = buildValidationBreakdown(item as ChapterValidationItem, plan?.chapter_targets?.find?.((planItem) => planItem.chapter === chapterNo) as any, response?.characters || []);
                  const failedTags = [breakdown.goal, breakdown.character, breakdown.progress, breakdown.wordCount, breakdown.echo].filter((section) => !section.value);
                  const expanded = expandedDebugKeys[`chapter-validation-${chapterNo}`] ?? false;
                  return (
                    <article key={`${chapterNo}-${idx}`} className="mini-card chapter-validation-card">
                      <div className="button-row">
                        <strong>第 {chapterNo} 章</strong>
                        <span className={`pill ${item.status === 'completed' ? '' : 'muted'}`}>{item.status || 'unknown'}</span>
                        {typeof item.word_count === 'number' ? <span className="pill muted">{item.word_count} 字</span> : null}
                        {item.target_words ? <span className="pill muted">目标 {item.target_words} 字</span> : null}
                        <button className="btn ghost small-btn" onClick={() => setExpandedDebugKeys((prev) => ({ ...prev, [`chapter-validation-${chapterNo}`]: !expanded }))}>{expanded ? '收起原始对象' : '查看原始对象'}</button>
                        <button className="btn ghost small-btn" onClick={() => void copyDebugJson(item, `chapter-validation-${chapterNo}`)}>复制 JSON</button>
                      </div>
                      <div className="button-row">
                        {breakdown.goal.value ? <span className="pill">目标</span> : <span className="pill muted">目标</span>}
                        {breakdown.character.value ? <span className="pill">人物</span> : <span className="pill muted">人物</span>}
                        {breakdown.progress.value ? <span className="pill">推进</span> : <span className="pill muted">推进</span>}
                        {breakdown.wordCount.value ? <span className="pill">字数</span> : <span className="pill muted">字数</span>}
                        {breakdown.echo.value ? <span className="pill">回显</span> : <span className="pill muted">回显</span>}
                      </div>
                      <div className="stack">
                        {failedTags.length ? failedTags.map((section) => (
                          <p key={`${chapterNo}-${section.label}`} className="hint">{section.label}：{section.reason || breakdown.summary}</p>
                        )) : <p className="hint">校验通过。</p>}
                        {expanded ? <pre className="debug-json-block">{stringifyJson(item)}</pre> : null}
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : <p className="hint">生成完成后会显示章节校验结果。</p>}
            <div className="button-row">{failedChapters.length ? <button className="btn primary" disabled={loading} onClick={() => void retryFailedChapters()}>补写失败章节</button> : null}</div>
          </section>
        </main>
      </div>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(<React.StrictMode><App /></React.StrictMode>);
