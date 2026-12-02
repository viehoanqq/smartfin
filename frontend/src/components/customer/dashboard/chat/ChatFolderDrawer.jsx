import { FolderOpen, MessageSquareText, Plus, Trash2 } from 'lucide-react';

function formatSessionTime(raw) {
  if (!raw) return '';
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit' });
}

export default function ChatFolderDrawer({
  sessions,
  activeSessionId,
  disabled,
  onSelectSession,
  onNewChat,
  onDeleteSession,
}) {
  return (
    <div className="border-b border-[#252A3A] bg-[#141722] px-4 py-3">
      <div className="mb-2 flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <FolderOpen size={14} className="text-blue-400" />
          Lịch sử trò chuyện ({sessions.length})
        </span>
        <button
          type="button"
          onClick={onNewChat}
          className="flex items-center gap-1 rounded-lg bg-blue-600/20 px-2.5 py-1 text-xs font-medium text-blue-300 hover:bg-blue-600/30 cursor-pointer"
        >
          <Plus size={13} /> Phiên mới
        </button>
      </div>

      {sessions.length === 0 ? (
        <p className="py-3 text-center text-xs text-slate-400">
          Chưa có cuộc trò chuyện nào được lưu.
        </p>
      ) : (
        <div className="max-h-56 space-y-1.5 overflow-y-auto custom-scrollbar pr-1">
          {sessions.map((s) => {
            const isActive = activeSessionId === s.id;
            return (
              <div
                key={s.id}
                className={`group flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs transition-colors ${
                  isActive
                    ? 'border-blue-500/50 bg-blue-500/15 text-white'
                    : 'border-[#252A3A] bg-[#181B26] text-slate-300 hover:border-[#37405A] hover:bg-[#1E2333]'
                }`}
              >
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onSelectSession(s.id)}
                  className="flex min-w-0 flex-1 items-center gap-2 text-left cursor-pointer disabled:opacity-50"
                >
                  <MessageSquareText
                    size={14}
                    className={isActive ? 'shrink-0 text-blue-400' : 'shrink-0 text-slate-400'}
                  />
                  <span className="truncate font-medium">{s.title}</span>
                  {s.created_at && (
                    <span className="ml-auto shrink-0 text-[10px] text-slate-400">
                      {formatSessionTime(s.created_at)}
                    </span>
                  )}
                </button>
                <button
                  type="button"
                  title="Xóa phiên này"
                  onClick={(e) => {
                    e.stopPropagation();
                    onDeleteSession(s.id);
                  }}
                  className="rounded p-1 text-slate-400 opacity-70 transition hover:bg-rose-500/20 hover:text-rose-400 hover:opacity-100 cursor-pointer"
                >
                  <Trash2 size={13} />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
