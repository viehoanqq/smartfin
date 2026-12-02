import React, { useState, useEffect, useRef, useCallback } from 'react';
import axios from 'axios';
import { Bell, CheckCheck, AlertTriangle, Sparkles, Info } from 'lucide-react';

const API_BASE = 'http://localhost:8000/api/v1';

export default function NotificationBell() {
  const [open, setOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);

  const openRef = useRef(false);
  const boxRef = useRef(null);

  useEffect(() => {
    openRef.current = open;
  }, [open]);

  const getHeaders = () => {
    const token =
      localStorage.getItem('access_token') ||
      localStorage.getItem('token') ||
      '';
    return token ? { Authorization: `Bearer ${token}` } : {};
  };

  const fetchUnreadCount = useCallback(async () => {
    try {
      const res = await axios.get(`${API_BASE}/notifications/unread-count`, {
        headers: getHeaders(),
      });
      const count = res.data?.unread_count ?? res.data?.count ?? 0;
      setUnreadCount(Number(count) || 0);
    } catch (err) {
      console.error('Lỗi lấy số thông báo chưa đọc:', err);
    }
  }, []);

  const fetchNotifications = useCallback(async (showSpinner = false) => {
    if (showSpinner) setLoading(true);
    try {
      const res = await axios.get(`${API_BASE}/notifications?page=1&page_size=10`, {
        headers: getHeaders(),
      });
      const list = Array.isArray(res.data?.items)
        ? res.data.items
        : Array.isArray(res.data)
          ? res.data
          : [];
      setItems(list);
    } catch (err) {
      console.error('Lỗi tải danh sách thông báo:', err);
    } finally {
      if (showSpinner) setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchUnreadCount();

    const handleRefresh = () => {
      fetchUnreadCount();
      if (openRef.current) {
        fetchNotifications(false);
      }
    };

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        handleRefresh();
      }
    };

    window.addEventListener('smartfin:notifications:refresh', handleRefresh);
    window.addEventListener('notifications-changed', handleRefresh);
    window.addEventListener('focus', handleRefresh);
    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      window.removeEventListener('smartfin:notifications:refresh', handleRefresh);
      window.removeEventListener('notifications-changed', handleRefresh);
      window.removeEventListener('focus', handleRefresh);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [fetchUnreadCount, fetchNotifications]);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const handleToggleOpen = () => {
    const nextState = !open;
    setOpen(nextState);
    if (nextState) {
      fetchUnreadCount();
      fetchNotifications(true);
    }
  };

  const handleMarkRead = async (notif) => {
    if (notif.is_read) return;
    try {
      await axios.patch(`${API_BASE}/notifications/${notif.id}/read`, {}, {
        headers: getHeaders(),
      });
      setItems((prev) =>
        prev.map((item) => (item.id === notif.id ? { ...item, is_read: true } : item))
      );
      setUnreadCount((prev) => Math.max(0, prev - 1));
    } catch (err) {
      console.error('Lỗi đánh dấu đã đọc:', err);
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await axios.patch(`${API_BASE}/notifications/read-all`, {}, {
        headers: getHeaders(),
      });
      setItems((prev) => prev.map((item) => ({ ...item, is_read: true })));
      setUnreadCount(0);
    } catch (err) {
      console.error('Lỗi đánh dấu tất cả đã đọc:', err);
    }
  };

  const renderTypeIcon = (type) => {
    if (
      type === 'budget_warning' ||
      type === 'budget_exceeded' ||
      type === 'budget_80' ||
      type === 'budget_100'
    ) {
      return <AlertTriangle size={15} className="text-amber-400 shrink-0 mt-0.5" />;
    }
    if (type === 'anomaly_expense' || type === 'saving_expired') {
      return <Sparkles size={15} className="text-rose-400 shrink-0 mt-0.5" />;
    }
    return <Info size={15} className="text-blue-400 shrink-0 mt-0.5" />;
  };

  return (
    <div className="relative" ref={boxRef}>
      <button
        type="button"
        onClick={handleToggleOpen}
        className="relative p-2.5 rounded-xl bg-[#141721] hover:bg-[#1e2330] text-gray-300 hover:text-white border border-[#252836] transition-all cursor-pointer"
        title="Thông báo"
      >
        <Bell size={18} />
        {unreadCount > 0 && (
          <span className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 mt-2 w-80 sm:w-96 bg-[#1a1f2e] border border-[#2d3347] rounded-2xl shadow-2xl z-50 overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-[#252836] bg-[#141721]/80">
            <span className="text-xs font-bold uppercase tracking-wider text-white">
              Thông báo ({unreadCount} chưa đọc)
            </span>
            {unreadCount > 0 && (
              <button
                type="button"
                onClick={handleMarkAllRead}
                className="flex items-center gap-1 text-[11px] font-semibold text-blue-400 hover:text-blue-300 cursor-pointer"
              >
                <CheckCheck size={14} /> Đọc tất cả
              </button>
            )}
          </div>

          <div className="max-h-96 overflow-y-auto divide-y divide-[#252836]">
            {loading ? (
              <div className="py-8 text-center text-xs text-gray-400">Đang tải thông báo...</div>
            ) : items.length === 0 ? (
              <div className="py-8 px-4 text-center text-xs text-gray-400">
                Chưa có thông báo nào. Mở trang Phân tích để quét cảnh báo mới.
              </div>
            ) : (
              items.map((n) => (
                <div
                  key={n.id}
                  onClick={() => handleMarkRead(n)}
                  className={`p-3.5 flex items-start gap-3 transition-colors cursor-pointer ${
                    n.is_read ? 'bg-transparent opacity-75' : 'bg-blue-500/5 hover:bg-blue-500/10'
                  }`}
                >
                  {renderTypeIcon(n.type)}
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-bold text-white truncate">{n.title}</p>
                      {!n.is_read && (
                        <span className="w-2 h-2 rounded-full bg-blue-400 shrink-0" />
                      )}
                    </div>
                    <p className="text-xs text-gray-300 mt-1 leading-relaxed">{n.content}</p>
                    {n.created_at && (
                      <p className="text-[10px] text-gray-500 mt-1">
                        {new Date(n.created_at).toLocaleString('vi-VN')}
                      </p>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}