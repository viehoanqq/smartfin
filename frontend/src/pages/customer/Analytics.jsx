import React, { useState, useEffect } from 'react';
import axios from 'axios';
import { Link } from 'react-router-dom';
import {
  BrainCircuit,
  AlertTriangle,
  Sparkles,
  TrendingUp,
  RefreshCw,
  ArrowUpRight,
  CalendarRange,
  PieChart,
} from 'lucide-react';

const API_BASE = 'http://localhost:8000/api/v1';

function renderHighlightedDescription(text = '', categoryNames = []) {
  const str = String(text);

  const sortedCats = [...new Set(categoryNames.filter(Boolean))].sort(
    (a, b) => b.length - a.length
  );
  const catPattern =
    sortedCats.length > 0
      ? `|${sortedCats.map((c) => c.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')}`
      : '';

  const regex = new RegExp(
    `(\\d[\\d.,]*\\s*đ|\\d+(?:[.,]\\d+)?%|\\btăng\\b|\\bgiảm\\b${catPattern})`,
    'gi'
  );

  const lowerCatSet = new Set(sortedCats.map((c) => c.toLowerCase()));
  const parts = str.split(regex);

  return parts.map((part, idx) => {
    if (!part) return null;
    const trimmed = part.trim();
    const lower = trimmed.toLowerCase();

    if (/^\d+(?:[.,]\d+)?%$/.test(trimmed)) {
      return (
        <span key={idx} className="font-bold text-white">
          {part}
        </span>
      );
    }

    if (lowerCatSet.has(lower)) {
      return (
        <span key={idx} className="font-bold text-amber-300">
          {part}
        </span>
      );
    }

    if (/^\d[\d.,]*\s*đ$/i.test(trimmed)) {
      return (
        <span key={idx} className="font-bold text-sky-300">
          {part}
        </span>
      );
    }

    if (lower === 'tăng') {
      return (
        <span key={idx} className="font-bold text-rose-400">
          {part}
        </span>
      );
    }

    if (lower === 'giảm') {
      return (
        <span key={idx} className="font-bold text-emerald-400">
          {part}
        </span>
      );
    }

    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

export default function Analytics() {
  const [data, setData] = useState(null);
  const [categoryNames, setCategoryNames] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const fetchOverview = async () => {
    setLoading(true);
    setError('');
    try {
      const token = localStorage.getItem('access_token');
      const headers = { Authorization: `Bearer ${token}` };

      const [res, catRes] = await Promise.all([
        axios.get(`${API_BASE}/analytics/overview?sync_notifications=true`, { headers }),
        axios.get(`${API_BASE}/categories`, { headers }).catch(() => ({ data: [] })),
      ]);

      setData(res.data);

      const rawCats = Array.isArray(catRes?.data)
        ? catRes.data
        : catRes?.data?.items || catRes?.data?.data || [];
      setCategoryNames(rawCats.map((c) => c.name).filter(Boolean));
    } catch (err) {
      console.error('Lỗi tải phân tích thông minh:', err);
      setError(err.response?.data?.detail || 'Không thể tải dữ liệu phân tích.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchOverview();
  }, []);

  const summary = data?.summary || {};
  const warnings = data?.early_warnings || [];
  const anomalies = data?.anomalies || [];
  const insights = data?.insights || [];
  const forecast = data?.forecast || null;
  const budget503020 = data?.budget_suggestion_50_30_20 || null;

  const allocCards = budget503020?.allocations
    ? [
        { key: 'needs', ...budget503020.allocations.needs_50, accent: 'text-sky-300' },
        { key: 'wants', ...budget503020.allocations.wants_30, accent: 'text-amber-300' },
        { key: 'savings', ...budget503020.allocations.savings_20, accent: 'text-emerald-400' },
      ]
    : [];

  return (
    <main className="flex-1 p-6 md:p-8 max-w-[1800px] mx-auto w-full text-white space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-[#1e2330]/60 p-6 rounded-2xl border border-[#252836] backdrop-blur-md">
        <div className="flex items-center gap-4">
          <div className="p-3 bg-blue-500/10 border border-blue-500/20 rounded-2xl text-blue-400">
            <BrainCircuit size={30} />
          </div>
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-white">Phân Tích Thông Minh</h1>
            <p className="text-gray-400 text-xs sm:text-sm mt-0.5">
              Dự báo chi tiêu, cảnh báo sớm ngân sách, phát hiện bất thường và nhận xét kỳ{' '}
              {data?.period ? `${data.period.month}/${data.period.year}` : 'hiện tại'}
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={fetchOverview}
          className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#141721] hover:bg-blue-600/20 text-gray-200 hover:text-blue-400 border border-[#252836] hover:border-blue-500/40 text-xs font-semibold transition-all cursor-pointer"
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Cập nhật phân tích
        </button>
      </div>

      {loading ? (
        <div className="flex justify-center items-center py-20">
          <div className="animate-spin rounded-full h-9 w-9 border-b-2 border-blue-500" />
        </div>
      ) : error ? (
        <div className="bg-rose-500/10 border border-rose-500/30 text-rose-300 p-5 rounded-2xl text-sm">
          {error}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="bg-[#1e2330] p-5 rounded-2xl border border-[#252836]">
              <p className="text-base sm:text-lg font-bold text-white tracking-tight">
                Chi tiêu trung bình / ngày
              </p>
              <p className="text-2xl font-extrabold text-white mt-2.5">
                {Number(summary.daily_average_expense || 0).toLocaleString('vi-VN')} đ
              </p>
            </div>

            <div className="bg-[#1e2330] p-5 rounded-2xl border border-[#252836]">
              <p className="text-base sm:text-lg font-bold text-white tracking-tight">
                Tổng chi trong tháng
              </p>
              <p className="text-2xl font-extrabold text-blue-400 mt-2.5">
                {Number(summary.total_expense || 0).toLocaleString('vi-VN')} đ
              </p>
            </div>

            <div className="bg-[#1e2330] p-5 rounded-2xl border border-[#252836]">
              <p className="text-base sm:text-lg font-bold text-white tracking-tight">
                Cảnh báo ngân sách
              </p>
              <p className="text-2xl font-extrabold text-amber-400 mt-2.5">
                {summary.warning_count ?? warnings.length}
              </p>
            </div>

            <div className="bg-[#1e2330] p-5 rounded-2xl border border-[#252836]">
              <p className="text-base sm:text-lg font-bold text-white tracking-tight">
                Giao dịch bất thường
              </p>
              <p className="text-2xl font-extrabold text-rose-400 mt-2.5">
                {summary.anomaly_count ?? anomalies.length}
              </p>
            </div>
          </div>

          {/* FR44: DỰ BÁO CHI TIÊU THÁNG TỚI & THEO DANH MỤC */}
          {forecast && (
            <section className="bg-[#1e2330] p-6 rounded-2xl border border-[#252836] space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
                  <CalendarRange size={18} className="text-cyan-400" />
                  Dự báo chi tiêu kỳ {forecast.target_period}
                </h2>
                <span className="text-xs font-semibold px-3 py-1 rounded-full bg-cyan-500/10 border border-cyan-500/30 text-cyan-300 w-fit">
                  Độ tin cậy: {forecast.confidence_level} ±{forecast.margin_percent}%
                </span>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <div className="bg-[#141721] p-5 rounded-xl border border-[#252836] flex flex-col justify-center">
                  <p className="text-sm font-bold text-gray-300">Tổng chi dự kiến tháng tới</p>
                  <p className="text-2xl font-extrabold text-cyan-400 mt-2">
                    {Number(forecast.predicted_total_expense || 0).toLocaleString('vi-VN')} đ
                  </p>
                  <p className="text-xs text-gray-300 mt-2.5 leading-relaxed">
                    Khoảng tin cậy{' '}
                    <span className="font-bold text-sky-300">
                      {Number(forecast.confidence_low || 0).toLocaleString('vi-VN')} đ
                    </span>{' '}
                    –{' '}
                    <span className="font-bold text-sky-300">
                      {Number(forecast.confidence_high || 0).toLocaleString('vi-VN')} đ
                    </span>
                  </p>
                </div>

                <div className="lg:col-span-2 grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
                  {(forecast.by_category || []).length === 0 ? (
                    <div className="col-span-full bg-[#141721] p-4 rounded-xl border border-[#252836] text-xs text-gray-400 flex items-center justify-center">
                      Chưa đủ dữ liệu chi tiêu để dự báo theo từng danh mục.
                    </div>
                  ) : (
                    forecast.by_category.map((item) => (
                      <div
                        key={item.category_id}
                        className="bg-[#141721] p-4 rounded-xl border border-[#252836] space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <p className="text-sm font-bold text-amber-300 truncate">
                            {item.category_name}
                          </p>
                          <span className="text-xs font-bold text-white shrink-0">
                            {item.share_percent}%
                          </span>
                        </div>
                        <p className="text-base font-extrabold text-sky-300">
                          {Number(item.predicted_amount || 0).toLocaleString('vi-VN')} đ
                        </p>
                        <p className="text-[11px] text-gray-400">
                          {Number(item.confidence_low || 0).toLocaleString('vi-VN')} đ –{' '}
                          {Number(item.confidence_high || 0).toLocaleString('vi-VN')} đ
                        </p>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </section>
          )}

          {/* FR48: GỢI Ý NGÂN SÁCH 50/30/20 */}
          {budget503020 && (
            <section className="bg-[#1e2330] p-6 rounded-2xl border border-[#252836] space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
                  <PieChart size={18} className="text-blue-400" />
                  Gợi ý ngân sách 50/30/20
                </h2>
                <span className="text-xs text-gray-300">
                  Nền tính{' '}
                  <strong className="text-sky-300">
                    {Number(budget503020.base_income || 0).toLocaleString('vi-VN')} đ
                  </strong>
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {allocCards.map((c) => (
                  <div
                    key={c.key}
                    className="bg-[#141721] p-4 rounded-xl border border-[#252836] space-y-1.5"
                  >
                    <p className="text-sm font-bold text-white">{c.label}</p>
                    <p className={`text-xl font-extrabold ${c.accent}`}>
                      {Number(c.suggested_amount || 0).toLocaleString('vi-VN')} đ
                    </p>
                  </div>
                ))}
              </div>

              {(budget503020.category_suggestions || []).length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                  {budget503020.category_suggestions.map((s) => (
                    <div
                      key={s.category_id}
                      className="bg-[#141721] p-3.5 rounded-xl border border-[#252836] space-y-1"
                    >
                      <p className="text-xs sm:text-sm font-bold text-amber-300 truncate">
                        {s.category_name}
                      </p>
                      <p className="text-sm font-extrabold text-sky-300">
                        Đề xuất {Number(s.suggested_limit || 0).toLocaleString('vi-VN')} đ
                      </p>
                      <p className="text-[11px] text-gray-400">
                        Lịch sử {Number(s.history_spent || 0).toLocaleString('vi-VN')} đ · Tháng này{' '}
                        {Number(s.current_spent || 0).toLocaleString('vi-VN')} đ
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          <section className="space-y-3">
            <h2 className="text-xs font-bold uppercase tracking-wider text-gray-400 flex items-center gap-2 px-1">
              <TrendingUp size={15} className="text-blue-400" /> Insights tự động
            </h2>
            {insights.length === 0 ? (
              <div className="bg-[#1e2330]/50 p-6 rounded-2xl border border-[#252836] text-xs text-gray-400">
                Chưa đủ dữ liệu giao dịch trong tháng để rút ra nhận xét tự động.
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {insights.map((ins, idx) => (
                  <div
                    key={idx}
                    className="bg-[#1e2330] p-5 rounded-2xl border border-[#252836] space-y-2"
                  >
                    <h3 className="text-base font-bold text-white tracking-tight">{ins.title}</h3>
                    <p className="text-xs sm:text-sm text-gray-300 leading-relaxed">
                      {renderHighlightedDescription(ins.description, categoryNames)}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </section>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <section className="bg-[#1e2330] p-6 rounded-2xl border border-[#252836] space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-white flex items-center gap-2">
                  <AlertTriangle size={17} className="text-amber-400" /> Cảnh báo sớm ngân sách 
                </h2>
                <Link
                  to="/budget"
                  className="text-xs text-blue-400 hover:text-blue-300 flex items-center gap-1 font-semibold"
                >
                  Quản lý ngân sách <ArrowUpRight size={14} />
                </Link>
              </div>

              {warnings.length === 0 ? (
                <p className="text-xs text-gray-400 py-6 text-center bg-[#141721] rounded-xl border border-[#252836]">
                  Tất cả ngân sách hiện tại đều đang trong tầm kiểm soát.
                </p>
              ) : (
                <div className="space-y-3">
                  {warnings.map((w) => (
                    <div
                      key={w.budget_id}
                      className={`p-4 rounded-xl border ${
                        w.severity === 'critical'
                          ? 'bg-rose-500/10 border-rose-500/30'
                          : 'bg-amber-500/10 border-amber-500/30'
                      }`}
                    >
                      <div className="flex justify-between items-center text-sm font-bold mb-1">
                        <span className="text-white">{w.category_name}</span>
                        <span className={w.severity === 'critical' ? 'text-rose-400' : 'text-amber-400'}>
                          Đã dùng {w.usage_percent}%
                        </span>
                      </div>
                      <p className="text-xs text-gray-200 leading-relaxed">{w.message}</p>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="bg-[#1e2330] p-6 rounded-2xl border border-[#252836] space-y-4">
              <h2 className="text-sm font-bold text-white flex items-center gap-2">
                <Sparkles size={17} className="text-rose-400" /> Phát hiện chi tiêu bất thường
              </h2>

              {anomalies.length === 0 ? (
                <p className="text-xs text-gray-400 py-6 text-center bg-[#141721] rounded-xl border border-[#252836]">
                  Chưa phát hiện giao dịch chi nào vượt ngưỡng bất thường so với thói quen.
                </p>
              ) : (
                <div className="space-y-3">
                  {anomalies.map((a) => (
                    <div
                      key={a.transaction_id}
                      className="p-4 rounded-xl bg-[#141721] border border-[#252836] space-y-1"
                    >
                      <div className="flex justify-between items-center text-sm">
                        <span className="font-bold text-white">{a.note}</span>
                        <span className="font-extrabold text-rose-400">
                          {Number(a.amount || 0).toLocaleString('vi-VN')} đ
                        </span>
                      </div>
                      <p className="text-xs text-gray-300 leading-relaxed">{a.reason}</p>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </main>
  );
}