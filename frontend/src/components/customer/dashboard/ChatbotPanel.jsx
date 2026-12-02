import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bot, Folder, FolderOpen, Maximize2, Minimize2, Plus, Send, Sparkles, Trash2, X } from 'lucide-react';
import { chatAPI } from '../../../services/chatAPI';
import ChatFolderDrawer from './chat/ChatFolderDrawer';
import ChatMessageItem from './chat/ChatMessageItem';

const WELCOME_MSG = {
  id: 'welcome',
  role: 'model',
  content:
    'Xin chào! Tôi là trợ lý tài chính SmartFin. Bạn có thể hỏi về số dư ví, thu chi theo khoảng ngày, ngân sách, cảnh báo bất thường hoặc tiến độ mục tiêu tiết kiệm.',
  links: [],
  suggestions: [],
};

export default function ChatbotPanel({ isOpen, onClose, isFullscreen, setIsFullscreen }) {
  const navigate = useNavigate();
  const [sessions, setSessions] = useState([]);
  const [sessionId, setSessionId] = useState(null);
  const [messages, setMessages] = useState([WELCOME_MSG]);
  const [starterSuggestions, setStarterSuggestions] = useState([]);
  const [isFolderOpen, setIsFolderOpen] = useState(false);
  const [input, setInput] = useState('');
  const [pending, setPending] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const endRef = useRef(null);
  const restoredRef = useRef(false);

  useEffect(() => {
    if (!isOpen || restoredRef.current) return;
    restoredRef.current = true;
    let active = true;
    setLoading(true);
    const restore = async () => {
      try {
        const [saved, sugData] = await Promise.all([
          chatAPI.sessions(),
          chatAPI.suggestions().catch(() => ({ suggestions: [] })),
        ]);
        if (!active) return;
        setSessions(saved);
        setStarterSuggestions(sugData?.suggestions || []);
        if (saved.length) {
          const history = await chatAPI.messages(saved[0].id);
          if (!active) return;
          setSessionId(saved[0].id);
          setMessages(history.length ? history : [WELCOME_MSG]);
        }
      } catch {
        if (active) setError('Không tải được lịch sử trò chuyện.');
      } finally {
        if (active) setLoading(false);
      }
    };
    restore();
    return () => {
      active = false;
      restoredRef.current = false;
    };
  }, [isOpen]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, pending]);

  const openSession = async (id) => {
    setLoading(true);
    setError('');
    setIsFolderOpen(false);
    try {
      const data = await chatAPI.messages(id);
      setSessionId(id);
      setMessages(data.length ? data : [WELCOME_MSG]);
    } catch {
      setError('Không tải được cuộc trò chuyện.');
    } finally {
      setLoading(false);
    }
  };

  const startNewChat = () => {
    setSessionId(null);
    setMessages([WELCOME_MSG]);
    setIsFolderOpen(false);
    setError('');
  };

  const removeSession = async (targetId = sessionId) => {
    if (!targetId || pending || !window.confirm('Xóa cuộc trò chuyện này?')) return;
    try {
      await chatAPI.remove(targetId);
      setSessions((old) => old.filter((s) => s.id !== targetId));
      if (targetId === sessionId) {
        setSessionId(null);
        setMessages([WELCOME_MSG]);
      }
      setError('');
    } catch {
      setError('Không xóa được cuộc trò chuyện.');
    }
  };

  const send = async (overrideText) => {
    const question = (typeof overrideText === 'string' ? overrideText : input).trim();
    if (!question || pending || loading) return;
    setPending(true);
    setError('');
    setIsFolderOpen(false);
    if (typeof overrideText !== 'string') setInput('');
    setMessages((old) => [...old, { id: `local-${Date.now()}`, role: 'user', content: question }]);
    try {
      const result = await chatAPI.send(question, sessionId);
      setSessionId(result.session_id);
      setMessages((old) => [...old, result.message]);
      if (!sessionId) {
        setSessions((old) => [
          { id: result.session_id, title: question.slice(0, 80), created_at: new Date().toISOString() },
          ...old,
        ]);
      }
    } catch (err) {
      setMessages((old) => old.slice(0, -1));
      if (typeof overrideText !== 'string') setInput(question);
      setError(err.response?.data?.detail || 'Không gửi được tin nhắn. Vui lòng thử lại.');
    } finally {
      setPending(false);
    }
  };

  const handleNavigateLink = (href) => {
    if (!href) return;
    navigate(href);
    if (window.innerWidth < 640 || isFullscreen) {
      if (isFullscreen) setIsFullscreen(false);
      else onClose();
    }
  };

  return (
    <aside
      aria-label="Trợ lý SmartFin"
      className={`fixed right-0 z-[100] flex flex-col border-l border-[#252A3A] bg-[#0F111A] text-slate-100 shadow-2xl shadow-black/60 transition-transform duration-300 ${
        isOpen ? 'translate-x-0' : 'translate-x-full'
      } ${isFullscreen ? 'inset-0 w-full' : 'top-0 h-full w-full sm:w-[420px]'}`}
    >
      <header className="flex items-center justify-between border-b border-[#252A3A] bg-[#181B26] px-4 py-3.5">
        <div className="flex items-center gap-3">
          <span className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-tr from-blue-600 to-indigo-500 text-white shadow-lg shadow-blue-500/25">
            <Bot size={19} />
          </span>
          <div>
            <h2 className="text-sm font-semibold text-white">Trợ lý SmartFin</h2>
            <p className="text-xs text-slate-400">Hỏi về tài chính của bạn</p>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            aria-label="Thư mục lịch sử"
            aria-expanded={isFolderOpen}
            title="Lịch sử cuộc trò chuyện"
            disabled={loading}
            onClick={() => setIsFolderOpen((prev) => !prev)}
            className={`relative rounded-lg p-2 transition-colors cursor-pointer disabled:opacity-40 ${
              isFolderOpen ? 'bg-blue-500/20 text-blue-300' : 'text-slate-300 hover:bg-[#252A3A] hover:text-white'
            }`}
          >
            {isFolderOpen ? <FolderOpen size={18} /> : <Folder size={18} />}
            {sessions.length > 0 && (
              <span className="absolute -top-0.5 -right-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-blue-600 px-1 text-[10px] font-bold text-white">
                {sessions.length}
              </span>
            )}
          </button>
          <button
            type="button"
            aria-label="Cuộc trò chuyện mới"
            title="Cuộc trò chuyện mới"
            disabled={pending || loading}
            onClick={startNewChat}
            className="rounded-lg p-2 text-slate-300 transition-colors cursor-pointer hover:bg-[#252A3A] hover:text-white disabled:opacity-40"
          >
            <Plus size={18} />
          </button>
          <button
            type="button"
            aria-label="Xóa cuộc trò chuyện"
            title="Xóa cuộc trò chuyện"
            disabled={!sessionId || pending || loading}
            onClick={() => removeSession(sessionId)}
            className="rounded-lg p-2 text-slate-300 transition-colors cursor-pointer hover:bg-rose-500/15 hover:text-rose-400 disabled:opacity-30"
          >
            <Trash2 size={18} />
          </button>
          <button
            type="button"
            aria-label="Đổi kích thước"
            title={isFullscreen ? 'Thu nhỏ' : 'Phóng to'}
            onClick={() => setIsFullscreen(!isFullscreen)}
            className="hidden rounded-lg p-2 text-slate-300 transition-colors cursor-pointer hover:bg-[#252A3A] hover:text-white sm:block"
          >
            {isFullscreen ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
          </button>
          <button
            type="button"
            aria-label="Đóng"
            title="Đóng"
            onClick={onClose}
            className="rounded-lg p-2 text-slate-300 transition-colors cursor-pointer hover:bg-[#252A3A] hover:text-white"
          >
            <X size={19} />
          </button>
        </div>
      </header>

      {isFolderOpen && (
        <ChatFolderDrawer
          sessions={sessions}
          activeSessionId={sessionId}
          disabled={pending || loading}
          onSelectSession={openSession}
          onNewChat={startNewChat}
          onDeleteSession={removeSession}
        />
      )}

        <div className="flex-1 space-y-4 overflow-y-auto custom-scrollbar bg-[#0F111A] px-4 py-4" aria-live="polite">
        {loading ? (
          <p className="text-sm text-slate-400">Đang tải cuộc trò chuyện...</p>
        ) : (
          messages.map((m, idx) => (
            <ChatMessageItem
              key={m.id || idx}
              message={m}
              onNavigateLink={handleNavigateLink}
            />
          ))
        )}

        {!loading && !pending && !sessionId && messages.length <= 1 && starterSuggestions.length > 0 && (
          <div className="rounded-2xl border border-[#252A3A] bg-[#161925] p-3">
            <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-300">
              <Sparkles size={13} className="text-blue-400" />
              Gợi ý câu hỏi cho bạn
            </p>
            <div className="flex flex-wrap gap-1.5">
              {starterSuggestions.map((sug, idx) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => send(sug)}
                  className="rounded-xl border border-[#2E3448] bg-[#181B26] px-3 py-1.5 text-left text-xs text-slate-200 transition hover:border-blue-500/50 hover:bg-blue-500/15 hover:text-white cursor-pointer"
                >
                  {sug}
                </button>
              ))}
            </div>
          </div>
        )}

        {pending && (
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <span className="h-2 w-2 animate-pulse rounded-full bg-blue-400" />
            Trợ lý đang phân tích & trả lời...
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="border-t border-[#252A3A] bg-[#181B26] p-4">
        {error && (
          <p role="alert" className="mb-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-300">
            {error}
          </p>
        )}
        <div className="flex items-end gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            maxLength={500}
            rows={2}
            placeholder="Ví dụ: Tháng này tôi chi bao nhiêu?"
            className="min-h-12 flex-1 resize-none rounded-xl border border-[#2E3448] bg-[#0F111A] px-3.5 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 outline-none transition focus:border-blue-500"
          />
          <button
            type="button"
            aria-label="Gửi tin nhắn"
            disabled={pending || loading || !input.trim()}
            onClick={() => send()}
            className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-lg shadow-blue-600/20 transition hover:from-blue-500 hover:to-indigo-500 disabled:opacity-40 cursor-pointer"
          >
            <Send size={18} />
          </button>
        </div>
        <p className="mt-2 text-[11px] text-slate-400">
          Dữ liệu được lấy an toàn theo tài khoản của bạn. Trợ lý chỉ tra cứu, không tự sửa giao dịch.
        </p>
      </div>
    </aside>
  );
}
