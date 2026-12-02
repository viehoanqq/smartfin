import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowDownLeft, ArrowUpRight, Loader2, PiggyBank, Search, X } from 'lucide-react';
import axiosClient from '../../services/axiosClient';
import { transactionAPI } from '../../services/transactionAPI';

const TYPE_META = {
  income: { sign: '+', amountClass: 'text-emerald-400', Icon: ArrowDownLeft, dotClass: 'bg-emerald-500/15 text-emerald-400' },
  saving: { sign: '-', amountClass: 'text-blue-400', Icon: PiggyBank, dotClass: 'bg-blue-500/15 text-blue-400' },
  expense: { sign: '-', amountClass: 'text-rose-400', Icon: ArrowUpRight, dotClass: 'bg-rose-500/15 text-rose-400' },
};

function formatDateTime(raw) {
  if (!raw) return '--';
  let str = String(raw).trim();
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(str)) {
    str = `${str}Z`;
  }
  const d = new Date(str);
  if (Number.isNaN(d.getTime())) return '--';
  return d.toLocaleString('vi-VN', {
    timeZone: 'Asia/Ho_Chi_Minh',
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function HighlightKeyword({ text, keyword }) {
  const source = String(text || 'Không có ghi chú');
  const needle = String(keyword || '').trim();
  if (!needle) return source;
  const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const parts = source.split(new RegExp(`(${escaped})`, 'gi'));
  return parts.map((part, idx) =>
    part.toLowerCase() === needle.toLowerCase() ? (
      <mark key={idx} className="rounded bg-blue-500/25 px-0.5 text-sky-300">
        {part}
      </mark>
    ) : (
      part
    )
  );
}

export default function TransactionSearchBar() {
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [isOpen, setIsOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState({ items: [], total: 0 });
  const [categories, setCategories] = useState({});
  const [activeIdx, setActiveIdx] = useState(-1);

  const containerRef = useRef(null);
  const reqSeqRef = useRef(0);
  const catsLoadedRef = useRef(false);

  const ensureCategoriesLoaded = async () => {
    if (catsLoadedRef.current) return;
    catsLoadedRef.current = true;
    try {
      const list = await axiosClient.get('/categories');
      if (Array.isArray(list)) {
        const map = {};
        list.forEach((c) => {
          map[c.id] = c.name;
        });
        setCategories(map);
      }
    } catch {
      catsLoadedRef.current = false;
    }
  };

  useEffect(() => {
    const handleOutside = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, []);

  useEffect(() => {
    const trimmed = query.trim();
    if (!trimmed) return undefined;

    const seq = ++reqSeqRef.current;
    const timer = setTimeout(async () => {
      try {
        await ensureCategoriesLoaded();
        const res = await transactionAPI.getTransactions({ q: trimmed, page: 1, size: 6 });
        if (seq !== reqSeqRef.current) return;
        const items = Array.isArray(res?.items) ? res.items : Array.isArray(res) ? res : [];
        const total = typeof res?.total === 'number' ? res.total : items.length;
        setResults({ items, total });
        setActiveIdx(-1);
      } catch {
        if (seq === reqSeqRef.current) setResults({ items: [], total: 0 });
      } finally {
        if (seq === reqSeqRef.current) setLoading(false);
      }
    }, 200);

    return () => clearTimeout(timer);
  }, [query]);

  const handleQueryChange = (nextVal) => {
    setQuery(nextVal);
    const trimmed = nextVal.trim();
    if (!trimmed) {
      reqSeqRef.current += 1;
      setResults({ items: [], total: 0 });
      setLoading(false);
      setIsOpen(false);
      setActiveIdx(-1);
    } else {
      setIsOpen(true);
      setLoading(true);
    }
  };

  const openTransaction = (txnId) => {
    setIsOpen(false);
    navigate(`/transactions?txn_id=${txnId}`);
  };

  const openAllResults = () => {
    const trimmed = query.trim();
    if (!trimmed) return;
    setIsOpen(false);
    navigate(`/transactions?q=${encodeURIComponent(trimmed)}`);
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Escape') {
      setIsOpen(false);
      return;
    }
    if (e.key === 'ArrowDown' && results.items.length > 0) {
      e.preventDefault();
      setIsOpen(true);
      setActiveIdx((prev) => (prev + 1) % results.items.length);
      return;
    }
    if (e.key === 'ArrowUp' && results.items.length > 0) {
      e.preventDefault();
      setActiveIdx((prev) => (prev <= 0 ? results.items.length - 1 : prev - 1));
      return;
    }
    if (e.key === 'Enter') {
      e.preventDefault();
      if (activeIdx >= 0 && results.items[activeIdx]) {
        openTransaction(results.items[activeIdx].id);
      } else {
        openAllResults();
      }
    }
  };

  const trimmedQuery = query.trim();

  return (
    <div ref={containerRef} className="relative hidden md:block w-64 lg:w-72">
      <Search size={16} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-gray-500" />
      <input
        type="text"
        value={query}
        onChange={(e) => handleQueryChange(e.target.value)}
        onFocus={() => {
          if (trimmedQuery) setIsOpen(true);
        }}
        onKeyDown={handleKeyDown}
        placeholder="Tìm kiếm giao dịch..."
        aria-label="Tìm kiếm giao dịch"
        className="w-full rounded-full border border-[#2d3142] bg-[#181920] py-2.5 pl-10 pr-9 text-sm text-white placeholder-gray-500 transition-colors focus:border-blue-500 focus:outline-none"
      />

      {loading ? (
        <Loader2 size={15} className="absolute right-3.5 top-1/2 -translate-y-1/2 animate-spin text-blue-400" />
      ) : (
        query && (
          <button
            type="button"
            aria-label="Xóa từ khóa tìm kiếm"
            onClick={() => handleQueryChange('')}
            className="absolute right-3 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-gray-400 hover:bg-[#252836] hover:text-white cursor-pointer"
          >
            <X size={14} />
          </button>
        )
      )}

      {isOpen && trimmedQuery && (
        <div className="absolute right-0 top-full z-50 mt-2 w-96 max-w-[90vw] overflow-hidden rounded-2xl border border-[#2E3448] bg-[#181B26] shadow-2xl shadow-black/70">
          <div className="flex items-center justify-between border-b border-[#252A3A] bg-[#12151E] px-4 py-2.5 text-xs">
            <span className="font-semibold text-slate-300">
              Kết quả cho <span className="text-sky-300">"{trimmedQuery}"</span>
            </span>
            <span className="text-slate-400">{results.total} giao dịch</span>
          </div>

          {loading && results.items.length === 0 ? (
            <div className="px-4 py-5 text-center text-xs text-slate-400">
              Đang tìm giao dịch...
            </div>
          ) : results.items.length === 0 ? (
            <div className="px-4 py-5 text-center text-xs text-slate-400">
              Không tìm thấy giao dịch nào khớp "{trimmedQuery}".
            </div>
          ) : (
            <div className="max-h-80 divide-y divide-[#252A3A] overflow-y-auto custom-scrollbar">
              {results.items.map((txn, idx) => {
                const meta = TYPE_META[txn.type] || TYPE_META.expense;
                const Icon = meta.Icon;
                const catName = categories[txn.category_id] || (txn.type === 'saving' ? 'Tiết kiệm' : 'Giao dịch');
                const isActive = idx === activeIdx;
                return (
                  <button
                    key={txn.id}
                    type="button"
                    onClick={() => openTransaction(txn.id)}
                    className={`flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left transition cursor-pointer ${
                      isActive ? 'bg-blue-500/15' : 'hover:bg-[#202432]'
                    }`}
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-xl ${meta.dotClass}`}>
                        <Icon size={15} />
                      </span>
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-white">
                          <HighlightKeyword text={txn.note || catName} keyword={trimmedQuery} />
                        </p>
                        <p className="mt-0.5 truncate text-[11px] text-slate-400">
                          <span className="text-slate-300">{catName}</span> · {formatDateTime(txn.txn_date || txn.create_at)}
                        </p>
                      </div>
                    </div>
                    <span className={`shrink-0 text-sm font-semibold whitespace-nowrap ${meta.amountClass}`}>
                      {meta.sign}
                      {Number(txn.amount || 0).toLocaleString('vi-VN')} đ
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          {results.total > 0 && (
            <button
              type="button"
              onClick={openAllResults}
              className="flex w-full items-center justify-between border-t border-[#252A3A] bg-[#12151E] px-4 py-2.5 text-xs font-semibold text-blue-400 transition hover:bg-[#1B2030] hover:text-blue-300 cursor-pointer"
            >
              <span>Xem tất cả {results.total} kết quả</span>
              <ArrowUpRight size={14} />
            </button>
          )}
        </div>
      )}
    </div>
  );
}
