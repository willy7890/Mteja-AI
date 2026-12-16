import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownUp,
  BadgePercent,
  Boxes,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Edit3,
  Loader2,
  Package,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  TrendingDown,
  TrendingUp,
  X,
  XCircle,
} from 'lucide-react';
import { apiAuthDelete, apiAuthPatch, apiAuthPost, apiGet } from '../api/Client';

const emptyForm = {
  name: '',
  sku: '',
  class_name: '',
  quantity: 0,
  min_stock_threshold: 0,
  buying_price: '',
  price: '',
  min_selling_price: '',
  max_selling_price: '',
  default_selling_price: '',
  max_discount_percent: 0,
  ai_auto_discount_enabled: false,
  ai_approval_required: true,
  expiry_date: '',
};

function toNum(v, fallback = 0) {
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}
function money(v) {
  if (v === null || v === undefined || v === '') return '—';
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  return `TZS ${n.toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 })}`;
}
function fmtDate(v) {
  if (!v) return '—';
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return String(v);
  return d.toLocaleString();
}
function stockStatus(item) {
  const qty = toNum(item.quantity);
  const threshold = toNum(item.min_stock_threshold);
  if (qty <= 0) return { key: 'out', label: 'Out of stock', color: '#E5484D' };
  if (threshold > 0 && qty <= threshold) return { key: 'low', label: 'Low stock', color: '#F59E0B' };
  if (threshold > 0 && qty >= threshold * 5) return { key: 'over', label: 'Overstocked', color: '#3B82F6' };
  return { key: 'ok', label: 'In stock', color: '#22C55E' };
}

function Field({ label, children, hint }) {
  return (
    <label className="block">
      <div className="text-xs font-semibold mb-1.5">{label}</div>
      {children}
      {hint ? <div className="text-[11px] mt-1 opacity-70">{hint}</div> : null}
    </label>
  );
}

function Input(props) {
  const { t, style, ...rest } = props;
  return (
    <input
      {...rest}
      style={{
        width: '100%',
        padding: '10px 12px',
        borderRadius: 10,
        border: `1px solid ${t.border}`,
        background: t.bg,
        color: t.text,
        outline: 'none',
        ...style,
      }}
    />
  );
}

function Select(props) {
  const { t, style, children, ...rest } = props;
  return (
    <select
      {...rest}
      style={{
        width: '100%',
        padding: '10px 12px',
        borderRadius: 10,
        border: `1px solid ${t.border}`,
        background: t.bg,
        color: t.text,
        outline: 'none',
        ...style,
      }}
    >
      {children}
    </select>
  );
}

function Badge({ color, children }) {
  return (
    <span
      className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold"
      style={{ background: `${color}1A`, color }}
    >
      {children}
    </span>
  );
}

export default function StockPage({ t }) {
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const [items, setItems] = useState([]);
  const [summary, setSummary] = useState(null);
  const [recommendations, setRecommendations] = useState([]);
  const [actions, setActions] = useState([]);

  const [query, setQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [sortBy, setSortBy] = useState('name');
  const [page, setPage] = useState(1);
  const pageSize = 8;

  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(emptyForm);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');

  const [detail, setDetail] = useState(null); // stock item
  const [detailRec, setDetailRec] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [proposalPercent, setProposalPercent] = useState('');
  const [proposalReason, setProposalReason] = useState('');
  const [proposalBusy, setProposalBusy] = useState(false);

  const [actionBusyId, setActionBusyId] = useState(null);

  const loadAll = async (silent = false) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    setError('');
    try {
      const [stockRes, summaryRes, recRes, actionsRes] = await Promise.all([
        apiGet('/api/v1/stock/'),
        apiGet('/api/v1/stock/ai/summary').catch(() => null),
        apiGet('/api/v1/stock/ai/recommendations').catch(() => ({ recommendations: [] })),
        apiGet('/api/v1/stock/ai/actions').catch(() => []),
      ]);
      setItems(Array.isArray(stockRes) ? stockRes : (stockRes?.items || []));
      setSummary(summaryRes);
      setRecommendations(recRes?.recommendations || []);
      setActions(Array.isArray(actionsRes) ? actionsRes : []);
    } catch (e) {
      setError(e?.message || 'Failed to load stock data.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => { loadAll(); }, []);

  useEffect(() => { setPage(1); }, [query, categoryFilter, statusFilter, sortBy]);

  const categories = useMemo(() => {
    const set = new Set();
    items.forEach((i) => { if (i.class_name) set.add(i.class_name); });
    return Array.from(set).sort();
  }, [items]);

  const stats = useMemo(() => {
    const totalProducts = items.length;
    const totalQty = items.reduce((s, i) => s + toNum(i.quantity), 0);
    const totalValue = items.reduce((s, i) => s + toNum(i.price) * toNum(i.quantity), 0);
    const low = items.filter((i) => { const st = stockStatus(i).key; return st === 'low'; }).length;
    const out = items.filter((i) => stockStatus(i).key === 'out').length;
    const over = items.filter((i) => stockStatus(i).key === 'over').length;
    const withDiscount = items.filter((i) => toNum(i.max_discount_percent) > 0).length;
    return { totalProducts, totalQty, totalValue, low, out, over, withDiscount };
  }, [items]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    let list = items.filter((i) => {
      const st = stockStatus(i).key;
      const matchesQ = !q || [i.name, i.sku, i.class_name].some((v) => String(v || '').toLowerCase().includes(q));
      const matchesCat = categoryFilter === 'all' || i.class_name === categoryFilter;
      const matchesStatus = statusFilter === 'all' || st === statusFilter;
      return matchesQ && matchesCat && matchesStatus;
    });
    list.sort((a, b) => {
      if (sortBy === 'qty_asc') return toNum(a.quantity) - toNum(b.quantity);
      if (sortBy === 'qty_desc') return toNum(b.quantity) - toNum(a.quantity);
      if (sortBy === 'price_desc') return toNum(b.price) - toNum(a.price);
      if (sortBy === 'price_asc') return toNum(a.price) - toNum(b.price);
      if (sortBy === 'newest') return toNum(b.id) - toNum(a.id);
      return String(a.name || '').localeCompare(String(b.name || ''));
    });
    return list;
  }, [items, query, categoryFilter, statusFilter, sortBy]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const pageItems = filtered.slice((page - 1) * pageSize, page * pageSize);

  const recByStockId = useMemo(() => {
    const m = new Map();
    recommendations.forEach((r) => m.set(r.stock_id, r));
    return m;
  }, [recommendations]);

  const openCreate = () => {
    setEditing(null);
    setForm({ ...emptyForm });
    setFormError('');
    setShowForm(true);
  };
  const openEdit = (item) => {
    setEditing(item);
    setForm({
      name: item.name || '',
      sku: item.sku || '',
      class_name: item.class_name || '',
      quantity: toNum(item.quantity),
      min_stock_threshold: toNum(item.min_stock_threshold),
      buying_price: item.buying_price ?? '',
      price: item.price ?? '',
      min_selling_price: item.min_selling_price ?? '',
      max_selling_price: item.max_selling_price ?? '',
      default_selling_price: item.default_selling_price ?? '',
      max_discount_percent: item.max_discount_percent ?? 0,
      ai_auto_discount_enabled: !!item.ai_auto_discount_enabled,
      ai_approval_required: item.ai_approval_required !== false,
      expiry_date: item.expiry_date ? String(item.expiry_date).slice(0, 10) : '',
    });
    setFormError('');
    setShowForm(true);
  };

  const validateForm = () => {
    if (!form.name.trim()) return 'Product name is required.';
    if (!form.class_name.trim()) return 'Category is required.';
    if (form.price === '' || toNum(form.price) < 0) return 'Current selling price is required.';
    const minP = form.min_selling_price === '' ? null : toNum(form.min_selling_price);
    const maxP = form.max_selling_price === '' ? null : toNum(form.max_selling_price);
    const price = toNum(form.price);
    if (minP !== null && maxP !== null && minP > maxP) return 'Minimum selling price cannot be greater than maximum selling price.';
    if (minP !== null && price < minP) return 'Current selling price cannot be below minimum selling price.';
    if (maxP !== null && price > maxP) return 'Current selling price cannot be above maximum selling price.';
    const defP = form.default_selling_price === '' ? null : toNum(form.default_selling_price);
    if (defP !== null && minP !== null && defP < minP) return 'Default selling price cannot be below minimum selling price.';
    if (defP !== null && maxP !== null && defP > maxP) return 'Default selling price cannot be above maximum selling price.';
    const disc = toNum(form.max_discount_percent);
    if (disc < 0 || disc > 100) return 'Maximum discount must be between 0 and 100.';
    return '';
  };

  const buildPayload = () => {
    const payload = {
      name: form.name.trim(),
      sku: form.sku.trim() || null,
      class_name: form.class_name.trim(),
      quantity: parseInt(form.quantity || 0, 10),
      min_stock_threshold: parseInt(form.min_stock_threshold || 0, 10),
      buying_price: form.buying_price === '' ? null : String(form.buying_price),
      price: String(form.price),
      min_selling_price: form.min_selling_price === '' ? null : String(form.min_selling_price),
      max_selling_price: form.max_selling_price === '' ? null : String(form.max_selling_price),
      default_selling_price: form.default_selling_price === '' ? null : String(form.default_selling_price),
      max_discount_percent: String(form.max_discount_percent || 0),
      ai_auto_discount_enabled: !!form.ai_auto_discount_enabled,
      ai_approval_required: !!form.ai_approval_required,
      expiry_date: form.expiry_date ? new Date(`${form.expiry_date}T00:00:00`).toISOString() : null,
    };
    return payload;
  };

  const saveForm = async (e) => {
    e.preventDefault();
    const v = validateForm();
    if (v) { setFormError(v); return; }
    setSaving(true);
    setFormError('');
    try {
      const payload = buildPayload();
      if (editing) {
        await apiAuthPatch(`/api/v1/stock/${editing.id}`, payload);
        setNotice('Product updated successfully.');
      } else {
        await apiAuthPost('/api/v1/stock/', payload);
        setNotice('Product added successfully.');
      }
      setShowForm(false);
      setEditing(null);
      await loadAll(true);
    } catch (e2) {
      setFormError(e2?.message || 'Failed to save product.');
    } finally {
      setSaving(false);
    }
  };

  const removeItem = async (item) => {
    if (!window.confirm(`Delete "${item.name}"? This action cannot be undone.`)) return;
    try {
      await apiAuthDelete(`/api/v1/stock/${item.id}`);
      setNotice('Product deleted.');
      if (detail?.id === item.id) setDetail(null);
      await loadAll(true);
    } catch (e) {
      setError(e?.message || 'Failed to delete product.');
    }
  };
  const openDetail = async (item) => {
    setDetail(item);
    setDetailRec(recByStockId.get(item.id) || null);
    setProposalPercent('');
    setProposalReason(`Manual discount review for ${item.name}`);
    setDetailLoading(true);
    try {
      const rec = await apiAuthPost(`/api/v1/stock/${item.id}/ai/recommend`, {});
      setDetailRec(rec);
      if (rec?.discount_percent && Number(rec.discount_percent) > 0) {
        setProposalPercent(String(rec.discount_percent));
      }
    } catch {
      // keep local recommendation if available
    } finally {
      setDetailLoading(false);
    }
  };

  const submitProposal = async () => {
    if (!detail) return;
    const percent = toNum(proposalPercent, NaN);
    if (!Number.isFinite(percent) || percent < 0 || percent > 100) {
      setError('Enter a valid discount percentage between 0 and 100.');
      return;
    }
    setProposalBusy(true);
    setError('');
    try {
      const res = await apiAuthPost(`/api/v1/stock/${detail.id}/ai/discount`, {
        discount_percent: String(percent),
        reason: proposalReason || 'Merchant discount proposal',
        mode: 'approval_required',
        apply_now: false,
      });
      setNotice(res?.requires_approval
        ? `Discount proposal created for ${detail.name}. Approval is required before it is applied.`
        : `Discount processed for ${detail.name}.`);
      await loadAll(true);
      // refresh detail item
      const refreshed = (await apiGet('/api/v1/stock/')).find((x) => x.id === detail.id);
      if (refreshed) setDetail(refreshed);
    } catch (e) {
      setError(e?.message || 'Failed to create discount proposal.');
    } finally {
      setProposalBusy(false);
    }
  };

  const runAction = async (actionId, kind) => {
    setActionBusyId(`${kind}-${actionId}`);
    setError('');
    try {
      const path = kind === 'approve'
        ? `/api/v1/stock/ai/actions/${actionId}/approve`
        : kind === 'reject'
          ? `/api/v1/stock/ai/actions/${actionId}/reject`
          : `/api/v1/stock/ai/actions/${actionId}/restore`;
      await apiAuthPost(path, {});
      setNotice(kind === 'approve' ? 'Action approved and applied.' : kind === 'reject' ? 'Action rejected.' : 'Previous price restored.');
      await loadAll(true);
      if (detail) {
        const refreshed = (await apiGet('/api/v1/stock/')).find((x) => x.id === detail.id);
        if (refreshed) setDetail(refreshed);
      }
    } catch (e) {
      setError(e?.message || `Failed to ${kind} action.`);
    } finally {
      setActionBusyId(null);
    }
  };

  const proposedPreview = useMemo(() => {
    if (!detail) return null;
    const percent = toNum(proposalPercent, NaN);
    if (!Number.isFinite(percent)) return null;
    const current = toNum(detail.price);
    return Math.max(0, current * (100 - percent) / 100);
  }, [detail, proposalPercent]);

  const recentActivities = useMemo(() => actions.slice(0, 6), [actions]);
  if (loading) {
    return (
      <div className="p-6 md:p-8 flex items-center justify-center min-h-[60vh]">
        <div className="flex flex-col items-center gap-3">
          <Loader2 size={28} className="animate-spin" style={{ color: t.accent }} />
          <p className="text-sm" style={{ color: t.muted }}>Loading stock management...</p>
        </div>
      </div>
    );
  }

  const card = { background: t.card, border: `1px solid ${t.border}`, borderRadius: 16 };

  return (
    <div className="p-6 md:p-8 space-y-6 max-w-[1600px] mx-auto" style={{ color: t.text }}>
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold">Stock Management</h2>
          <p className="mt-1 text-sm" style={{ color: t.muted }}>
            Track inventory, control pricing limits, and review AI discount recommendations.
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <button
            onClick={() => loadAll(true)}
            className="inline-flex items-center gap-2 px-3 py-2 rounded-xl text-sm font-medium"
            style={{ background: t.surface, color: t.text, border: `1px solid ${t.border}` }}
          >
            <RefreshCw size={16} className={refreshing ? 'animate-spin' : ''} /> Refresh
          </button>
          <button
            onClick={openCreate}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold"
            style={{ background: t.accent, color: t.accentText }}
          >
            <Plus size={16} /> Add product
          </button>
        </div>
      </div>

      {error && (
        <div className="px-4 py-3 rounded-xl text-sm flex items-start justify-between gap-3" style={{ background: 'rgba(229,72,77,0.1)', color: '#E5484D', border: '1px solid rgba(229,72,77,0.2)' }}>
          <span>{error}</span>
          <button onClick={() => setError('')}><X size={16} /></button>
        </div>
      )}
      {notice && (
        <div className="px-4 py-3 rounded-xl text-sm flex items-start justify-between gap-3" style={{ background: 'rgba(34,197,94,0.1)', color: '#16A34A', border: '1px solid rgba(34,197,94,0.2)' }}>
          <span>{notice}</span>
          <button onClick={() => setNotice('')}><X size={16} /></button>
        </div>
      )}

      {/* Summary cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3">
        {[
          { label: 'Products', value: stats.totalProducts, icon: Package, color: t.accent },
          { label: 'Total units', value: stats.totalQty, icon: Boxes, color: '#3B82F6' },
          { label: 'Stock value', value: money(stats.totalValue), icon: TrendingUp, color: '#10B981' },
          { label: 'Low stock', value: stats.low, icon: AlertTriangle, color: '#F59E0B' },
          { label: 'Out of stock', value: stats.out, icon: XCircle, color: '#EF4444' },
          { label: 'Overstocked', value: stats.over, icon: TrendingDown, color: '#8B5CF6' },
          { label: 'Discount-ready', value: stats.withDiscount, icon: BadgePercent, color: '#06B6D4' },
        ].map((c) => {
          const Icon = c.icon;
          return (
            <div key={c.label} className="p-4" style={card}>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wide" style={{ color: t.muted }}>{c.label}</span>
                <Icon size={16} style={{ color: c.color }} />
              </div>
              <div className="mt-2 text-xl font-bold" style={{ color: t.text }}>{c.value}</div>
            </div>
          );
        })}
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* Stock table */}
        <div className="xl:col-span-2 p-4 md:p-5" style={card}>
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 mb-4">
            <div>
              <h3 className="font-semibold text-lg">Products & stock</h3>
              <p className="text-xs mt-1" style={{ color: t.muted }}>Manage products, quantities, and pricing limits. Click a row for details.</p>
            </div>
            <div className="text-xs" style={{ color: t.muted }}>{filtered.length} result(s)</div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3 mb-4">
            <div className="md:col-span-2 relative">
              <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2" style={{ color: t.muted }} />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search by name, SKU, category..."
                className="w-full pl-9 pr-3 py-2.5 rounded-xl text-sm"
                style={{ background: t.bg, color: t.text, border: `1px solid ${t.border}` }}
              />
            </div>
            <select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)} className="px-3 py-2.5 rounded-xl text-sm" style={{ background: t.bg, color: t.text, border: `1px solid ${t.border}` }}>
              <option value="all">All categories</option>
              {categories.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="px-3 py-2.5 rounded-xl text-sm" style={{ background: t.bg, color: t.text, border: `1px solid ${t.border}` }}>
              <option value="all">All statuses</option>
              <option value="ok">In stock</option>
              <option value="low">Low stock</option>
              <option value="out">Out of stock</option>
              <option value="over">Overstocked</option>
            </select>
          </div>

          <div className="flex items-center justify-between gap-3 mb-3">
            <div className="flex items-center gap-2 text-xs" style={{ color: t.muted }}>
              <ArrowDownUp size={14} />
              <span>Sort</span>
              <select value={sortBy} onChange={(e) => setSortBy(e.target.value)} className="px-2 py-1.5 rounded-lg text-xs" style={{ background: t.bg, color: t.text, border: `1px solid ${t.border}` }}>
                <option value="name">Name (A-Z)</option>
                <option value="newest">Newest</option>
                <option value="qty_asc">Quantity (low-high)</option>
                <option value="qty_desc">Quantity (high-low)</option>
                <option value="price_asc">Price (low-high)</option>
                <option value="price_desc">Price (high-low)</option>
              </select>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[980px] text-sm">
              <thead>
                <tr style={{ color: t.muted, borderBottom: `1px solid ${t.border}` }}>
                  {['Product', 'SKU', 'Category', 'Qty', 'Cost', 'Selling', 'Min price', 'Status', 'AI recommendation', 'Actions'].map((h) => (
                    <th key={h} className="text-left py-3 px-2 font-semibold text-xs uppercase tracking-wide">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {pageItems.length === 0 && (
                  <tr>
                    <td colSpan={10} className="py-10 text-center" style={{ color: t.muted }}>
                      <Package size={28} className="mx-auto mb-2 opacity-50" />
                      No products found. Add your first product to start tracking stock.
                    </td>
                  </tr>
                )}
                {pageItems.map((item) => {
                  const st = stockStatus(item);
                  const rec = recByStockId.get(item.id);
                  const recText = rec ? (Number(rec.discount_percent) > 0 ? `${rec.discount_percent}% off` : 'No discount') : '—';
                  return (
                    <tr key={item.id} className="cursor-pointer" style={{ borderBottom: `1px solid ${t.border}` }} onClick={() => openDetail(item)}>
                      <td className="py-3 px-2">
                        <div className="font-medium" style={{ color: t.text }}>{item.name}</div>
                        {item.expiry_date && <div className="text-[11px]" style={{ color: t.muted }}>Expiry: {String(item.expiry_date).slice(0, 10)}</div>}
                      </td>
                      <td className="py-3 px-2" style={{ color: t.muted }}>{item.sku || '—'}</td>
                      <td className="py-3 px-2">{item.class_name || '—'}</td>
                      <td className="py-3 px-2 font-medium">{item.quantity}</td>
                      <td className="py-3 px-2">{money(item.buying_price)}</td>
                      <td className="py-3 px-2">{money(item.price)}</td>
                      <td className="py-3 px-2">{money(item.min_selling_price)}</td>
                      <td className="py-3 px-2"><Badge color={st.color}>{st.label}</Badge></td>
                      <td className="py-3 px-2">
                        {rec ? (
                          <span className="text-xs" style={{ color: Number(rec.discount_percent) > 0 ? '#F59E0B' : t.muted }}>
                            {recText}
                          </span>
                        ) : <span style={{ color: t.muted }}>—</span>}
                      </td>
                      <td className="py-3 px-2" onClick={(e) => e.stopPropagation()}>
                        <div className="flex items-center gap-2">
                          <button className="p-2 rounded-lg" style={{ background: t.surface, color: t.text }} onClick={() => openEdit(item)} title="Edit"><Edit3 size={14} /></button>
                          <button className="p-2 rounded-lg" style={{ background: 'rgba(239,68,68,0.08)', color: '#EF4444' }} onClick={() => removeItem(item)} title="Delete"><Trash2 size={14} /></button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between mt-4 gap-3 flex-wrap">
            <div className="text-xs" style={{ color: t.muted }}>
              Page {page} of {totalPages}
            </div>
            <div className="flex items-center gap-2">
              <button disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))} className="p-2 rounded-lg disabled:opacity-40" style={{ background: t.surface, border: `1px solid ${t.border}` }}><ChevronLeft size={16} /></button>
              <button disabled={page >= totalPages} onClick={() => setPage((p) => Math.min(totalPages, p + 1))} className="p-2 rounded-lg disabled:opacity-40" style={{ background: t.surface, border: `1px solid ${t.border}` }}><ChevronRight size={16} /></button>
            </div>
          </div>
        </div>

        {/* AI insights */}
        <div className="p-4 md:p-5 space-y-4" style={card}>
          <div className="flex items-center gap-2">
            <Sparkles size={18} style={{ color: t.accent }} />
            <h3 className="font-semibold text-lg">AI stock insights</h3>
          </div>
          <p className="text-xs" style={{ color: t.muted }}>
            Recommendations are based on real inventory/pricing data from the backend. Sales-velocity history is not available in the current backend; signals use stock levels, thresholds, expiry, and configured price limits.
          </p>

          <div className="space-y-3 max-h-[520px] overflow-auto pr-1">
            {recommendations.length === 0 && <div className="text-sm" style={{ color: t.muted }}>No recommendations yet.</div>}
            {recommendations.slice(0, 8).map((r) => {
              const actionable = Number(r.discount_percent) > 0;
              const st = r.quantity <= 0 ? 'Out of stock' : (r.reason || '').toLowerCase().includes('low stock') ? 'Low / restock risk' : (r.reason || '').toLowerCase().includes('overstock') ? 'Overstocked' : actionable ? 'Discount candidate' : 'Stable';
              return (
                <div key={r.stock_id} className="p-3 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="font-medium text-sm">{r.name}</div>
                      <div className="text-[11px] mt-0.5" style={{ color: t.muted }}>{st} • Qty {r.quantity}</div>
                    </div>
                    <Badge color={actionable ? '#F59E0B' : '#64748B'}>{actionable ? `${r.discount_percent}%` : 'No action'}</Badge>
                  </div>
                  <div className="mt-2 text-xs" style={{ color: t.muted }}>
                    <div>Current: {money(r.current_price)} {actionable ? `→ ${money(r.proposed_price)}` : ''}</div>
                    <div>Min allowed: {money(r.min_selling_price)}</div>
                  </div>
                  <p className="mt-2 text-xs" style={{ color: t.text }}>{r.reason}</p>
                  <button className="mt-2 text-xs font-semibold underline" style={{ color: t.accent }} onClick={() => { const item = items.find((i) => i.id === r.stock_id); if (item) openDetail(item); }}>
                    Review product
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      </div>
      {/* Discount approvals / actions */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div className="xl:col-span-2 p-4 md:p-5" style={card}>
          <div className="flex items-center justify-between gap-3 mb-4">
            <div>
              <h3 className="font-semibold text-lg">Discount approval & history</h3>
              <p className="text-xs mt-1" style={{ color: t.muted }}>Review AI/merchant proposals. Approve, reject, or restore previous prices. Applied actions can be restored.</p>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-sm">
              <thead>
                <tr style={{ color: t.muted, borderBottom: `1px solid ${t.border}` }}>
                  {['Action', 'Product', 'Status', 'Old', 'Proposed/New', 'Discount', 'Reason', 'Date', 'Controls'].map((h) => (
                    <th key={h} className="text-left py-3 px-2 font-semibold text-xs uppercase tracking-wide">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {actions.length === 0 && (
                  <tr><td colSpan={9} className="py-8 text-center" style={{ color: t.muted }}>No discount actions yet.</td></tr>
                )}
                {actions.map((a) => {
                  const product = items.find((i) => i.id === a.stock_id);
                  const statusColor = a.status === 'pending' ? '#F59E0B' : a.status === 'applied' ? '#22C55E' : a.status === 'rejected' ? '#EF4444' : a.status === 'failed' ? '#EF4444' : '#64748B';
                  return (
                    <tr key={a.id} style={{ borderBottom: `1px solid ${t.border}` }}>
                      <td className="py-3 px-2 font-medium">#{a.id} {a.action_type}</td>
                      <td className="py-3 px-2">{product?.name || `Stock #${a.stock_id}`}</td>
                      <td className="py-3 px-2"><Badge color={statusColor}>{a.status}</Badge></td>
                      <td className="py-3 px-2">{money(a.old_price)}</td>
                      <td className="py-3 px-2">{money(a.new_price || a.proposed_price)}</td>
                      <td className="py-3 px-2">{a.discount_percent != null ? `${a.discount_percent}%` : '—'}</td>
                      <td className="py-3 px-2 max-w-[260px]"><div className="text-xs" style={{ color: t.muted }}>{a.reason || a.explanation || '—'}</div></td>
                      <td className="py-3 px-2 text-xs" style={{ color: t.muted }}>{fmtDate(a.created_at)}</td>
                      <td className="py-3 px-2">
                        <div className="flex items-center gap-2 flex-wrap">
                          {a.status === 'pending' && (
                            <>
                              <button disabled={actionBusyId === `approve-${a.id}`} onClick={() => runAction(a.id, 'approve')} className="px-2.5 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-50" style={{ background: 'rgba(34,197,94,0.12)', color: '#16A34A' }}>Approve</button>
                              <button disabled={actionBusyId === `reject-${a.id}`} onClick={() => runAction(a.id, 'reject')} className="px-2.5 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-50" style={{ background: 'rgba(239,68,68,0.1)', color: '#EF4444' }}>Reject</button>
                            </>
                          )}
                          {a.status === 'applied' && a.action_type !== 'restore' && (
                            <button disabled={actionBusyId === `restore-${a.id}`} onClick={() => runAction(a.id, 'restore')} className="px-2.5 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-50" style={{ background: t.surface, color: t.text, border: `1px solid ${t.border}` }}>Restore price</button>
                          )}
                          {a.status !== 'pending' && !(a.status === 'applied' && a.action_type !== 'restore') && <span className="text-xs" style={{ color: t.muted }}>—</span>}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <div className="p-4 md:p-5" style={card}>
          <h3 className="font-semibold text-lg mb-3">Recent stock activities</h3>
          <div className="space-y-3">
            {recentActivities.length === 0 && <div className="text-sm" style={{ color: t.muted }}>No recent activity. Stock changes and AI pricing actions will appear here.</div>}
            {recentActivities.map((a) => {
              const product = items.find((i) => i.id === a.stock_id);
              return (
                <div key={a.id} className="flex gap-3">
                  <div className="mt-0.5 w-2 h-2 rounded-full flex-shrink-0" style={{ background: a.status === 'applied' ? '#22C55E' : a.status === 'pending' ? '#F59E0B' : '#94A3B8' }} />
                  <div>
                    <div className="text-sm"><span className="font-medium">{product?.name || `Stock #${a.stock_id}`}</span> <span style={{ color: t.muted }}>— {a.action_type} ({a.status})</span></div>
                    <div className="text-[11px]" style={{ color: t.muted }}>{fmtDate(a.created_at)}</div>
                  </div>
                </div>
              );
            })}
          </div>
          <div className="mt-5 p-3 rounded-xl text-xs" style={{ background: t.surface, color: t.muted, border: `1px solid ${t.border}` }}>
            <div className="font-semibold mb-1" style={{ color: t.text }}>Backend note</div>
            Stock movement/purchase ledger, product images, and per-product sales history endpoints are not currently exposed by the backend. This UI uses real stock, AI summary, recommendation, and pricing-action endpoints.
          </div>
        </div>
      </div>
      {/* Product detail drawer */}
      {detail && (
        <div className="fixed inset-0 z-50 flex justify-end" style={{ background: 'rgba(0,0,0,0.35)' }} onClick={() => setDetail(null)}>
          <div className="h-full w-full max-w-2xl overflow-y-auto p-5 md:p-6" style={{ background: t.card, borderLeft: `1px solid ${t.border}` }} onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-4 mb-5">
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <h3 className="text-xl font-bold">{detail.name}</h3>
                  <Badge color={stockStatus(detail).color}>{stockStatus(detail).label}</Badge>
                </div>
                <p className="text-sm mt-1" style={{ color: t.muted }}>SKU: {detail.sku || '—'} • Category: {detail.class_name || '—'}</p>
              </div>
              <button onClick={() => setDetail(null)} className="p-2 rounded-lg" style={{ background: t.surface }}><X size={18} /></button>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-5">
              {[
                { label: 'Quantity', value: detail.quantity },
                { label: 'Cost price', value: money(detail.buying_price) },
                { label: 'Selling price', value: money(detail.price) },
                { label: 'Min price', value: money(detail.min_selling_price) },
              ].map((x) => (
                <div key={x.label} className="p-3 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
                  <div className="text-[11px] uppercase font-semibold" style={{ color: t.muted }}>{x.label}</div>
                  <div className="mt-1 font-semibold">{x.value}</div>
                </div>
              ))}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
              <div className="p-4 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
                <h4 className="font-semibold mb-3">Pricing configuration</h4>
                <div className="space-y-2 text-sm">
                  <div className="flex justify-between"><span style={{ color: t.muted }}>Current selling price</span><span>{money(detail.price)}</span></div>
                  <div className="flex justify-between"><span style={{ color: t.muted }}>Minimum selling price</span><span>{money(detail.min_selling_price)}</span></div>
                  <div className="flex justify-between"><span style={{ color: t.muted }}>Maximum selling price</span><span>{money(detail.max_selling_price)}</span></div>
                  <div className="flex justify-between"><span style={{ color: t.muted }}>Default selling price</span><span>{money(detail.default_selling_price)}</span></div>
                  <div className="flex justify-between"><span style={{ color: t.muted }}>Max discount</span><span>{toNum(detail.max_discount_percent)}%</span></div>
                  <div className="flex justify-between"><span style={{ color: t.muted }}>AI auto discount</span><span>{detail.ai_auto_discount_enabled ? 'Enabled (controlled)' : 'Off'}</span></div>
                  <div className="flex justify-between"><span style={{ color: t.muted }}>AI approval required</span><span>{detail.ai_approval_required ? 'Yes' : 'No'}</span></div>
                </div>
                <button onClick={() => { openEdit(detail); }} className="mt-4 inline-flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium" style={{ background: t.card, border: `1px solid ${t.border}` }}>
                  <Edit3 size={14} /> Edit pricing / product
                </button>
              </div>

              <div className="p-4 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
                <div className="flex items-center justify-between gap-2 mb-3">
                  <h4 className="font-semibold">AI stock analysis</h4>
                  {detailLoading && <Loader2 size={14} className="animate-spin" style={{ color: t.muted }} />}
                </div>
                {detailRec ? (
                  <div className="space-y-2 text-sm">
                    <div className="flex justify-between"><span style={{ color: t.muted }}>Recommendation</span><span>{Number(detailRec.discount_percent) > 0 ? `${detailRec.discount_percent}% discount` : 'No discount'}</span></div>
                    <div className="flex justify-between"><span style={{ color: t.muted }}>Recommended price</span><span>{money(detailRec.proposed_price)}</span></div>
                    <div className="flex justify-between"><span style={{ color: t.muted }}>Min permitted</span><span>{money(detailRec.min_selling_price)}</span></div>
                    <div className="text-xs p-3 rounded-lg" style={{ background: t.card, color: t.text, border: `1px solid ${t.border}` }}>
                      <span className="font-semibold">Why: </span>{detailRec.reason}
                      {detailRec.validation ? <div className="mt-1" style={{ color: t.muted }}>{detailRec.validation}</div> : null}
                    </div>
                  </div>
                ) : (
                  <div className="text-sm" style={{ color: t.muted }}>No recommendation loaded.</div>
                )}
              </div>
            </div>

            <div className="mt-5 p-4 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
              <h4 className="font-semibold mb-1">Propose / prepare discount</h4>
              <p className="text-xs mb-3" style={{ color: t.muted }}>
                Creates a backend-validated discount proposal. It will not be applied until approved (safe mode). Min/max and max-discount rules are enforced by backend.
              </p>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <Field label="Discount percent">
                  <Input t={t} type="number" min="0" max="100" step="0.01" value={proposalPercent} onChange={(e) => setProposalPercent(e.target.value)} placeholder="e.g. 5" />
                </Field>
                <Field label="Reason">
                  <Input t={t} value={proposalReason} onChange={(e) => setProposalReason(e.target.value)} placeholder="Reason for discount" />
                </Field>
                <Field label="Preview final price" hint={detail.min_selling_price != null ? `Min allowed: ${money(detail.min_selling_price)}` : 'No min price configured'}>
                  <div className="px-3 py-2.5 rounded-xl text-sm font-semibold" style={{ background: t.bg, border: `1px solid ${t.border}` }}>
                    {proposedPreview == null ? '—' : money(proposedPreview)}
                  </div>
                </Field>
              </div>
              <div className="mt-3 flex items-center gap-2">
                <button disabled={proposalBusy} onClick={submitProposal} className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold disabled:opacity-50" style={{ background: t.accent, color: t.accentText }}>
                  {proposalBusy ? <Loader2 size={14} className="animate-spin" /> : <BadgePercent size={14} />} Create proposal (approval required)
                </button>
                <span className="text-xs" style={{ color: t.muted }}>Respects merchant limits and backend validation.</span>
              </div>
            </div>

            <div className="mt-5 grid grid-cols-1 md:grid-cols-2 gap-5">
              <div className="p-4 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
                <h4 className="font-semibold mb-3">Stock movement history</h4>
                <div className="text-sm" style={{ color: t.muted }}>
                  No stock movement ledger endpoint is available in the current backend. Quantity updates are saved via the product update API, but historical movement records are not yet stored/exposed.
                </div>
              </div>
              <div className="p-4 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
                <h4 className="font-semibold mb-3">Sales performance</h4>
                <div className="text-sm" style={{ color: t.muted }}>
                  No per-product sales analytics endpoint is available in the current backend. AI recommendations currently use inventory/pricing/expiry signals only.
                </div>
              </div>
            </div>

            <div className="mt-5 p-4 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
              <h4 className="font-semibold mb-3">Discount / pricing action history (this product)</h4>
              <div className="space-y-2">
                {actions.filter((a) => a.stock_id === detail.id).length === 0 && (
                  <div className="text-sm" style={{ color: t.muted }}>No pricing actions for this product yet.</div>
                )}
                {actions.filter((a) => a.stock_id === detail.id).map((a) => {
                  const statusColor = a.status === 'pending' ? '#F59E0B' : a.status === 'applied' ? '#22C55E' : a.status === 'rejected' ? '#EF4444' : '#64748B';
                  return (
                    <div key={a.id} className="p-3 rounded-lg flex flex-col md:flex-row md:items-center justify-between gap-3" style={{ background: t.card, border: `1px solid ${t.border}` }}>
                      <div>
                        <div className="text-sm font-medium">#{a.id} {a.action_type} <Badge color={statusColor}>{a.status}</Badge></div>
                        <div className="text-xs mt-1" style={{ color: t.muted }}>
                          {money(a.old_price)} → {money(a.new_price || a.proposed_price)} ({a.discount_percent ?? 0}%)
                        </div>
                        <div className="text-xs mt-1" style={{ color: t.muted }}>{a.reason || a.explanation}</div>
                      </div>
                      <div className="flex items-center gap-2">
                        {a.status === 'pending' && (
                          <>
                            <button disabled={actionBusyId === `approve-${a.id}`} onClick={() => runAction(a.id, 'approve')} className="px-2.5 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-50" style={{ background: 'rgba(34,197,94,0.12)', color: '#16A34A' }}>Approve</button>
                            <button disabled={actionBusyId === `reject-${a.id}`} onClick={() => runAction(a.id, 'reject')} className="px-2.5 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-50" style={{ background: 'rgba(239,68,68,0.1)', color: '#EF4444' }}>Reject</button>
                          </>
                        )}
                        {a.status === 'applied' && a.action_type !== 'restore' && (
                          <button disabled={actionBusyId === `restore-${a.id}`} onClick={() => runAction(a.id, 'restore')} className="px-2.5 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-50" style={{ background: t.surface, color: t.text, border: `1px solid ${t.border}` }}>Restore</button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      )}
      {/* Create/Edit modal */}
      {showForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4" style={{ background: 'rgba(0,0,0,0.35)' }} onClick={() => !saving && setShowForm(false)}>
          <div className="w-full max-w-4xl max-h-[90vh] overflow-y-auto rounded-2xl p-5 md:p-6" style={{ background: t.card, border: `1px solid ${t.border}` }} onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-4 mb-5">
              <div>
                <h3 className="text-xl font-bold">{editing ? 'Edit product' : 'Add product'}</h3>
                <p className="text-sm mt-1" style={{ color: t.muted }}>Set product details, stock quantity, and smart pricing limits.</p>
              </div>
              <button onClick={() => !saving && setShowForm(false)} className="p-2 rounded-lg" style={{ background: t.surface }}><X size={18} /></button>
            </div>

            {formError && <div className="mb-4 px-4 py-3 rounded-xl text-sm" style={{ background: 'rgba(239,68,68,0.1)', color: '#EF4444' }}>{formError}</div>}

            <form onSubmit={saveForm} className="space-y-5">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <Field label="Product name *">
                  <Input t={t} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Milk 500ml" required />
                </Field>
                <Field label="SKU / product code">
                  <Input t={t} value={form.sku} onChange={(e) => setForm({ ...form, sku: e.target.value })} placeholder="e.g. MILK-500" />
                </Field>
                <Field label="Category *" hint="Uses backend 'class' field.">
                  <Input t={t} value={form.class_name} onChange={(e) => setForm({ ...form, class_name: e.target.value })} placeholder="e.g. Dairy" required />
                </Field>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <Field label="Quantity available *">
                  <Input t={t} type="number" min="0" value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} />
                </Field>
                <Field label="Low stock threshold">
                  <Input t={t} type="number" min="0" value={form.min_stock_threshold} onChange={(e) => setForm({ ...form, min_stock_threshold: e.target.value })} />
                </Field>
                <Field label="Expiry date (optional)">
                  <Input t={t} type="date" value={form.expiry_date} onChange={(e) => setForm({ ...form, expiry_date: e.target.value })} />
                </Field>
                <Field label="Max discount (%)">
                  <Input t={t} type="number" min="0" max="100" step="0.01" value={form.max_discount_percent} onChange={(e) => setForm({ ...form, max_discount_percent: e.target.value })} />
                </Field>
              </div>

              <div className="p-4 rounded-xl" style={{ background: t.surface, border: `1px solid ${t.border}` }}>
                <h4 className="font-semibold mb-3">Smart pricing configuration</h4>
                <div className="grid grid-cols-1 md:grid-cols-5 gap-4">
                  <Field label="Cost price (buying)">
                    <Input t={t} type="number" min="0" step="0.01" value={form.buying_price} onChange={(e) => setForm({ ...form, buying_price: e.target.value })} placeholder="TZS" />
                  </Field>
                  <Field label="Current selling price *">
                    <Input t={t} type="number" min="0" step="0.01" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} placeholder="TZS" required />
                  </Field>
                  <Field label="Min selling price">
                    <Input t={t} type="number" min="0" step="0.01" value={form.min_selling_price} onChange={(e) => setForm({ ...form, min_selling_price: e.target.value })} placeholder="TZS" />
                  </Field>
                  <Field label="Max selling price">
                    <Input t={t} type="number" min="0" step="0.01" value={form.max_selling_price} onChange={(e) => setForm({ ...form, max_selling_price: e.target.value })} placeholder="TZS" />
                  </Field>
                  <Field label="Default selling price">
                    <Input t={t} type="number" min="0" step="0.01" value={form.default_selling_price} onChange={(e) => setForm({ ...form, default_selling_price: e.target.value })} placeholder="TZS" />
                  </Field>
                </div>

                <div className="mt-4 grid grid-cols-1 md:grid-cols-3 gap-4">
                  <div className="p-3 rounded-xl" style={{ background: t.card, border: `1px solid ${t.border}` }}>
                    <div className="text-xs font-semibold mb-1" style={{ color: t.muted }}>Discount preview</div>
                    {(() => {
                      const p = toNum(form.price);
                      const d = toNum(form.max_discount_percent);
                      const final = p * (100 - d) / 100;
                      const minP = form.min_selling_price === '' ? null : toNum(form.min_selling_price);
                      const violatesMin = minP !== null && final < minP;
                      return (
                        <div>
                          <div className="text-sm">Max discount ({d}%) final price: <span className="font-semibold">{money(final)}</span></div>
                          {violatesMin && <div className="text-xs mt-1" style={{ color: '#EF4444' }}>Warning: this goes below min selling price ({money(minP)}). Backend will block unsafe discount application.</div>}
                        </div>
                      );
                    })()}
                  </div>
                  <label className="flex items-center gap-3 p-3 rounded-xl cursor-pointer" style={{ background: t.card, border: `1px solid ${t.border}` }}>
                    <input type="checkbox" checked={!!form.ai_auto_discount_enabled} onChange={(e) => setForm({ ...form, ai_auto_discount_enabled: e.target.checked })} />
                    <div>
                      <div className="text-sm font-medium">Allow controlled AI auto-discount</div>
                      <div className="text-[11px]" style={{ color: t.muted }}>Only when backend rules allow and limits are safe.</div>
                    </div>
                  </label>
                  <label className="flex items-center gap-3 p-3 rounded-xl cursor-pointer" style={{ background: t.card, border: `1px solid ${t.border}` }}>
                    <input type="checkbox" checked={!!form.ai_approval_required} onChange={(e) => setForm({ ...form, ai_approval_required: e.target.checked })} />
                    <div>
                      <div className="text-sm font-medium">Require approval before applying</div>
                      <div className="text-[11px]" style={{ color: t.muted }}>Recommended. Keeps merchant in control.</div>
                    </div>
                  </label>
                </div>
              </div>

              <div className="text-xs" style={{ color: t.muted }}>
                Missing backend fields not shown as fake inputs: product image, description, stock movement ledger, per-product sales history. Category is stored using the existing backend `class` field.
              </div>

              <div className="flex items-center justify-end gap-3 pt-2">
                <button type="button" onClick={() => !saving && setShowForm(false)} className="px-4 py-2 rounded-xl text-sm font-medium" style={{ background: t.surface, border: `1px solid ${t.border}` }}>Cancel</button>
                <button type="submit" disabled={saving} className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold disabled:opacity-50" style={{ background: t.accent, color: t.accentText }}>
                  {saving ? <Loader2 size={14} className="animate-spin" /> : null}
                  {editing ? 'Save changes' : 'Add product'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
