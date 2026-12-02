import { ArrowUpRight, BarChart2, Layers, PiggyBank, Receipt, Wallet } from 'lucide-react';
import MarkdownMessage from './ChatMarkdown';

function getLinkMetaUI(link) {
  if (link.kind === 'transaction') {
    return {
      Icon: Receipt,
      style: 'border-sky-500/30 bg-sky-500/10 hover:bg-sky-500/20 text-sky-200',
      iconClass: 'text-sky-400',
    };
  }
  if (link.kind === 'saving') {
    return {
      Icon: PiggyBank,
      style: 'border-emerald-500/30 bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-200',
      iconClass: 'text-emerald-400',
    };
  }
  if (link.href?.startsWith('/budget')) {
    return {
      Icon: Layers,
      style: 'border-amber-500/30 bg-amber-500/10 hover:bg-amber-500/20 text-amber-200',
      iconClass: 'text-amber-400',
    };
  }
  if (link.href?.startsWith('/wallets')) {
    return {
      Icon: Wallet,
      style: 'border-indigo-500/30 bg-indigo-500/10 hover:bg-indigo-500/20 text-indigo-200',
      iconClass: 'text-indigo-400',
    };
  }
  return {
    Icon: BarChart2,
    style: 'border-[#2E3448] bg-[#12151E] hover:border-blue-500/50 hover:bg-[#1B2030] text-slate-200',
    iconClass: 'text-blue-400',
  };
}

export default function ChatMessageItem({ message, onNavigateLink }) {
  const isUser = message.role === 'user';
  const links = Array.isArray(message.links) ? message.links : [];

  return (
    <div className={`flex flex-col ${isUser ? 'items-end' : 'items-start'}`}>
      <div
        className={`max-w-[90%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
          isUser
            ? 'bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-md shadow-blue-600/20 whitespace-pre-wrap'
            : 'border border-[#2E3448] bg-[#181B26] text-slate-100 shadow-sm'
        }`}
      >
        {isUser ? message.content : <MarkdownMessage content={message.content} />}

        {!isUser && links.length > 0 && (
          <div className="mt-3 border-t border-[#282E42] pt-2.5">
            <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Truy cập nhanh
            </p>
            <div className="flex flex-col gap-1.5">
              {links.map((lk, idx) => {
                const { Icon, style, iconClass } = getLinkMetaUI(lk);
                return (
                  <button
                    key={`${lk.href}-${idx}`}
                    type="button"
                    onClick={() => onNavigateLink(lk.href)}
                    className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left text-xs transition cursor-pointer ${style}`}
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <Icon size={14} className={`shrink-0 ${iconClass}`} />
                      <div className="min-w-0">
                        <div className="truncate font-semibold">{lk.label}</div>
                        {lk.meta && <div className="truncate text-[11px] opacity-80">{lk.meta}</div>}
                      </div>
                    </div>
                    <ArrowUpRight size={14} className="shrink-0 opacity-80" />
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
