import { useState, useRef, useEffect } from 'react';
import {
  Bot,
  Sparkles,
  Send,
  Trash2,
  RefreshCw,
  Save,
  Check,
} from 'lucide-react';
import { apiPost } from '../api';
import { API_BASE_URL } from '../api/Client';
import { useLanguage } from '../i18n/LanguageContext';

function AiAgentPage() {
  const getStatusDotClass = (status) => {
    if (!status || !status.configured || !status.reachable) return 'bg-[#F59E0B]';
    return 'bg-[#22C55E]';
  };
  const [activeTab, setActiveTab] = useState('teach');

  const [businessDesc, setBusinessDesc] = useState('');
  const [productsServices, setProductsServices] = useState('');
  const [pricingPolicy, setPricingPolicy] = useState('');
  const [deliveryLocations, setDeliveryLocations] = useState('');
  const [faqItems, setFaqItems] = useState([]);
  const [newFaqQ, setNewFaqQ] = useState('');
  const [newFaqA, setNewFaqA] = useState('');

  const [tone, setTone] = useState('friendly');
  const [savedSuccess, setSavedSuccess] = useState(false);

  const [simMessages, setSimMessages] = useState([]);
  const [simInput, setSimInput] = useState('');
  const [isSimTyping, setIsSimTyping] = useState(false);
  const [conversationId, setConversationId] = useState(null);
  const [providerStatus, setProviderStatus] = useState(null);
  const { language, setLanguage, tr } = useLanguage();

  const scrollRef = useRef(null);

  const scrollToBottom = () => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  };

  const checkProviderStatus = async () => {
    try {
      const res = await fetch(`${API_BASE_URL || 'http://127.0.0.1:8000'}/api/v1/ai/models`);
      const data = await res.json();
      setProviderStatus(data.health || { provider: 'unknown', configured: false });
    } catch {
      setProviderStatus({ provider: 'unknown', configured: false, reachable: false });
    }
  };

  useEffect(() => {
    scrollToBottom();
    checkProviderStatus();
  }, []);

  useEffect(() => { scrollToBottom(); }, [simMessages]);

  const handleSimSend = async (e) => {
    e.preventDefault();
    if (!simInput.trim()) return;

    const userText = simInput.trim();
    setSimMessages((prev) => [...prev, { sender: 'user', text: userText }]);
    setSimInput('');
    setIsSimTyping(true);

    try {
      // Use the real AI simulator endpoint backed by the shared Gemini agent.
      const res = await apiPost('/api/v1/ai/generate-reply', {
        message: userText,
        conversation_id: conversationId,
        channel: 'simulator',
        language,
      });
      if (res.conversation_id && !conversationId) {
        setConversationId(res.conversation_id);
      }

      const failed = res.success === false || res.ok === false || res.fallback === true;
      if (failed) {
        setSimMessages((prev) => [
          ...prev,
          {
            sender: 'ai',
            text:
              res.reply || `${tr('ai.requestFailed')} ${tr('ai.retryLater')}`,
            intent: 'Error',
            latency: '—',
            error: true,
          },
        ]);
      } else {
        setSimMessages((prev) => [
          ...prev,
          {
            sender: 'ai',
            text: res.reply || tr('ai.fallbackReply'),
            intent:
              res.intent && res.intent !== 'general_inquiry'
                ? `${res.intent}${res.escalate ? ' · Escalated' : ''}${res.requires_approval ? ' · Approval required' : ''}`
                : res.escalate
                  ? 'Escalated'
                  : res.requires_approval
                    ? 'Approval required'
                    : 'Completed',
            latency: res.iterations ? `${res.iterations} step(s)` : '—',
            data: res.tool_results,
            pending_actions: res.pending_actions,
          },
        ]);
      }
    } catch (err) {
      const detail =
        err?.response?.data?.detail ||
        err?.detail ||
        err?.message ||
        'AI service unavailable';
      setSimMessages((prev) => [
        ...prev,
        {
          sender: 'ai',
          text: `${tr('ai.requestFailed')} (${detail})`,
          intent: 'Error',
          latency: '—',
          error: true,
        },
      ]);
    } finally {
      setIsSimTyping(false);
      scrollToBottom();
    }
  };

  const handleSaveConfig = () => {
    setSavedSuccess(true);
    setTimeout(() => setSavedSuccess(false), 2500);
    // Baadaye: apiPost('/api/v1/ai-agent/config', { businessDesc, ... })
  };

  const handleAddFaq = (e) => {
    e.preventDefault();
    if (!newFaqQ || !newFaqA) return;
    setFaqItems([...faqItems, { q: newFaqQ, a: newFaqA }]);
    setNewFaqQ('');
    setNewFaqA('');
  };

  return (
    <div className="p-6 md:p-8 max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="bg-white p-6 rounded-2xl border border-[#E2E4DF] flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-[#10231C] text-[#35D98A] flex items-center justify-center">
            <Bot className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-xl font-extrabold text-[#10231C]">{tr('ai.title')}</h2>
              <span className="flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-[#35D98A]/20 text-[#10231C]">
                <span className="w-2 h-2 rounded-full bg-[#287A59] animate-pulse" />
                {tr('ai.online')}
              </span>
            </div>
            <p className="text-xs text-[#68756F] mt-0.5">
              {tr('ai.subtitle')}
            </p>
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex items-center gap-1 border-b border-[#E2E4DF] overflow-x-auto pb-1">
        {[
          { id: 'teach', label: tr('ai.tab.teach') },
          { id: 'tone', label: tr('ai.tab.tone') },
          { id: 'rules', label: tr('ai.tab.rules') },
          { id: 'hours', label: tr('ai.tab.hours') },
          { id: 'inventory', label: tr('ai.tab.inventory') },
          { id: 'preview', label: tr('ai.tab.preview') },
        ].map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`px-4 py-2.5 text-xs font-bold border-b-2 transition-colors whitespace-nowrap ${
              activeTab === tab.id
                ? 'border-[#287A59] text-[#287A59]'
                : 'border-transparent text-[#68756F] hover:text-[#10231C]'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* TAB 1: Teach */}
      {activeTab === 'teach' && (
        <div className="space-y-6">
          <div className="bg-white p-6 rounded-2xl border border-[#E2E4DF] space-y-6">
            <div className="flex items-center justify-between border-b border-[#E2E4DF] pb-4">
              <div>
                <h3 className="text-base font-bold text-[#10231C]">
                  {tr('ai.teachTitle')}
                </h3>
                <p className="text-xs text-[#68756F]">
                  {tr('ai.teachSubtitle')}
                </p>
              </div>
              <button
                onClick={handleSaveConfig}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#287A59] text-white text-xs font-bold"
              >
                {savedSuccess ? <Check className="w-3.5 h-3.5" /> : <Save className="w-3.5 h-3.5" />}
                {savedSuccess ? tr('ai.saved') : tr('ai.saveKnowledge')}
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-xs font-bold text-[#10231C] mb-1.5">
                  {tr('ai.businessDescription')}
                </label>
                <textarea
                  rows={4}
                  value={businessDesc}
                  onChange={(e) => setBusinessDesc(e.target.value)}
                  placeholder={tr('ai.businessDescriptionPlaceholder')}
                  className="w-full p-3 text-xs rounded-xl border border-[#E2E4DF] bg-[#F7F6F1] focus:bg-white focus:outline-none focus:border-[#287A59]"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-[#10231C] mb-1.5">
                  {tr('ai.productsServices')}
                </label>
                <textarea
                  rows={4}
                  value={productsServices}
                  onChange={(e) => setProductsServices(e.target.value)}
                  placeholder={tr('ai.productsPlaceholder')}
                  className="w-full p-3 text-xs rounded-xl border border-[#E2E4DF] bg-[#F7F6F1] focus:bg-white focus:outline-none focus:border-[#287A59]"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-[#10231C] mb-1.5">
                  {tr('ai.pricingPayment')}
                </label>
                <textarea
                  rows={4}
                  value={pricingPolicy}
                  onChange={(e) => setPricingPolicy(e.target.value)}
                  placeholder={tr('ai.pricingPlaceholder')}
                  className="w-full p-3 text-xs rounded-xl border border-[#E2E4DF] bg-[#F7F6F1] focus:bg-white focus:outline-none focus:border-[#287A59]"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-[#10231C] mb-1.5">
                  {tr('ai.locationsDelivery')}
                </label>
                <textarea
                  rows={4}
                  value={deliveryLocations}
                  onChange={(e) => setDeliveryLocations(e.target.value)}
                  placeholder={tr('ai.locationsPlaceholder')}
                  className="w-full p-3 text-xs rounded-xl border border-[#E2E4DF] bg-[#F7F6F1] focus:bg-white focus:outline-none focus:border-[#287A59]"
                />
              </div>
            </div>
          </div>

          {/* FAQs */}
          <div className="bg-white p-6 rounded-2xl border border-[#E2E4DF] space-y-4">
            <h3 className="text-sm font-bold text-[#10231C]">{tr('ai.faqs')}</h3>
            <p className="text-xs text-[#68756F]">
              {tr('ai.faqsSubtitle')}
            </p>

            <div className="space-y-3">
              {faqItems.length === 0 && (
                <p className="text-xs text-[#68756F]">{tr('ai.noFaqs')}</p>
              )}
              {faqItems.map((faq, idx) => (
                <div
                  key={idx}
                  className="p-3.5 rounded-xl bg-[#F7F6F1] border border-[#E2E4DF] space-y-1"
                >
                  <div className="flex items-center justify-between text-xs font-bold text-[#10231C]">
                    <span>Q: {faq.q}</span>
                    <button
                      onClick={() => setFaqItems(faqItems.filter((_, i) => i !== idx))}
                      className="text-[#68756F] hover:text-red-600 p-1"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  <p className="text-xs text-[#68756F]">A: {faq.a}</p>
                </div>
              ))}
            </div>

            <form onSubmit={handleAddFaq} className="pt-3 border-t border-[#E2E4DF] space-y-3">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <input
                  type="text"
                  placeholder={tr('ai.question')}
                  value={newFaqQ}
                  onChange={(e) => setNewFaqQ(e.target.value)}
                  className="p-2.5 text-xs rounded-xl border border-[#E2E4DF] bg-[#F7F6F1] focus:bg-white focus:outline-none"
                />
                <input
                  type="text"
                  placeholder={tr('ai.answer')}
                  value={newFaqA}
                  onChange={(e) => setNewFaqA(e.target.value)}
                  className="p-2.5 text-xs rounded-xl border border-[#E2E4DF] bg-[#F7F6F1] focus:bg-white focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={!newFaqQ || !newFaqA}
                className="px-4 py-2 rounded-xl bg-[#10231C] text-white text-xs font-bold disabled:opacity-50"
              >
                {tr('ai.addFaq')}
              </button>
            </form>
          </div>
        </div>
      )}

      {/* TAB 2: Tone */}
      {activeTab === 'tone' && (
        <div className="bg-white p-6 rounded-2xl border border-[#E2E4DF] space-y-6">
          <div>
            <h3 className="text-base font-bold text-[#10231C]">{tr('ai.toneTitle')}</h3>
            <p className="text-xs text-[#68756F]">
              {tr('ai.toneSubtitle')}
            </p>
          </div>

          <div>
            <label className="block text-xs font-bold text-[#10231C] mb-2">{tr('ai.persona')}</label>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {[
                { id: 'friendly', title: tr('ai.warmFriendly') },
                { id: 'professional', title: tr('ai.professional') },
                { id: 'energetic', title: tr('ai.energetic') },
              ].map((item) => (
                <div
                  key={item.id}
                  onClick={() => setTone(item.id)}
                  className={`p-4 rounded-xl border cursor-pointer ${
                    tone === item.id
                      ? 'border-[#287A59] bg-[#287A59]/5'
                      : 'border-[#E2E4DF]'
                  }`}
                >
                  <h4 className="text-xs font-bold text-[#10231C]">{item.title}</h4>
                </div>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-[#10231C] mb-2">{tr('ai.language')}</label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {[
                { id: 'sw', title: tr('ai.swahiliFirst') },
                { id: 'en', title: tr('ai.englishFirst') },
              ].map((item) => (
                <div
                  key={item.id}
                  onClick={() => setLanguage(item.id)}
                  className={`p-4 rounded-xl border cursor-pointer ${
                    language === item.id
                      ? 'border-[#287A59] bg-[#287A59]/5'
                      : 'border-[#E2E4DF]'
                  }`}
                >
                  <h4 className="text-xs font-bold text-[#10231C]">{item.title}</h4>
                </div>
              ))}
            </div>
          </div>

          <div className="pt-4 border-t border-[#E2E4DF] flex justify-end">
            <button
              onClick={handleSaveConfig}
              className="px-4 py-2 rounded-xl bg-[#287A59] text-white text-xs font-bold"
            >
              {tr('ai.saveTone')}
            </button>
          </div>
        </div>
      )}

      {/* TAB 3: Rules */}
      {activeTab === 'rules' && (
        <div className="bg-white p-6 rounded-2xl border border-[#E2E4DF] space-y-6">
          <div>
            <h3 className="text-base font-bold text-[#10231C]">{tr('ai.rulesTitle')}</h3>
            <p className="text-xs text-[#68756F]">
              {tr('ai.rulesSubtitle')}
            </p>
          </div>
          <div className="space-y-3">
            {[
              {
                title: tr('ai.highValueOrders'),
                desc: tr('ai.highValueDesc'),
              },
              {
                title: tr('ai.customerFrustration'),
                desc: tr('ai.customerFrustrationDesc'),
              },
              {
                title: tr('ai.paymentIssues'),
                desc: tr('ai.paymentIssuesDesc'),
              },
            ].map((rule, idx) => (
              <div
                key={idx}
                className="p-4 rounded-xl border border-[#E2E4DF] flex items-center justify-between gap-4"
              >
                <div>
                  <h4 className="text-xs font-bold text-[#10231C]">{rule.title}</h4>
                  <p className="text-xs text-[#68756F] mt-0.5">{rule.desc}</p>
                </div>
                <input type="checkbox" defaultChecked className="w-4 h-4 rounded" />
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 4: Hours */}
      {activeTab === 'hours' && (
        <div className="bg-white p-6 rounded-2xl border border-[#E2E4DF] space-y-6">
          <div>
            <h3 className="text-base font-bold text-[#10231C]">{tr('ai.hoursTitle')}</h3>
            <p className="text-xs text-[#68756F]">
              {tr('ai.hoursSubtitle')}
            </p>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="p-4 rounded-xl bg-[#F7F6F1] border border-[#E2E4DF] space-y-2 text-xs">
              <h4 className="font-bold text-[#10231C]">{tr('ai.storeHours')}</h4>
              <div className="flex justify-between">
                <span className="text-[#68756F]">{tr('ai.monFri')}</span>
                <span className="font-semibold">08:00 – 19:00</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#68756F]">{tr('ai.saturday')}</span>
                <span className="font-semibold">09:00 – 18:00</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#68756F]">{tr('ai.sunday')}</span>
                <span className="font-semibold">{tr('ai.closed')}</span>
              </div>
            </div>
            <div className="p-4 rounded-xl bg-[#287A59]/10 border border-[#287A59]/20">
              <div className="flex items-center gap-2 mb-2">
                <Sparkles className="w-4 h-4 text-[#287A59]" />
                <h4 className="text-xs font-bold text-[#10231C]">{tr('ai.aiCoverage')}</h4>
              </div>
              <p className="text-xs text-[#68756F]">
                {tr('ai.aiCoverageDesc')}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* TAB 5: Simulator */}

      {activeTab === 'inventory' && (
        <div className="space-y-6 animate-in fade-in duration-300">
          <div className="bg-white rounded-2xl border border-[#E2E4DF] p-6 md:p-8 space-y-4">
            <div className="flex items-center justify-between gap-4">
              <div>
                <h3 className="text-base font-bold text-[#10231C]">{tr('ai.inventoryTitle')}</h3>
                <p className="text-xs text-[#68756F] mt-1">{tr('ai.inventoryDesc')}</p>
              </div>
              <button onClick={loadInventoryAI} className="px-4 py-2 rounded-xl border border-[#E2E4DF] text-sm font-semibold">{tr('ai.refresh')}</button>
            </div>
            {inventoryError && <div className="text-sm text-red-600">{inventoryError}</div>}
            {inventoryLoading && <div className="text-sm text-[#68756F]">{tr('ai.loading')}</div>}
            {inventorySummary && (
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <div className="p-3 rounded-xl bg-[#F3F1EA]"><div className="text-xs text-[#68756F]">{tr('ai.products')}</div><div className="text-lg font-bold">{inventorySummary.total_products}</div></div>
                <div className="p-3 rounded-xl bg-[#F3F1EA]"><div className="text-xs text-[#68756F]">{tr('ai.totalUnits')}</div><div className="text-lg font-bold">{inventorySummary.total_units}</div></div>
                <div className="p-3 rounded-xl bg-[#F3F1EA]"><div className="text-xs text-[#68756F]">{tr('ai.inventoryValue')}</div><div className="text-lg font-bold">{inventorySummary.inventory_value}</div></div>
                <div className="p-3 rounded-xl bg-[#F3F1EA]"><div className="text-xs text-[#68756F]">{tr('ai.lowStock')}</div><div className="text-lg font-bold">{inventorySummary.low_stock_count}</div></div>
              </div>
            )}
          </div>
          <div className="bg-white rounded-2xl border border-[#E2E4DF] p-6 md:p-8 space-y-4">
            <h3 className="text-base font-bold text-[#10231C]">{tr('ai.discountRecommendations')}</h3>
            {recommendations.map((r) => (
              <div key={r.stock_id} className="border border-[#E2E4DF] rounded-xl p-4 flex flex-col md:flex-row md:items-center justify-between gap-3">
                <div>
                  <div className="font-semibold text-[#10231C]">{r.name} <span className="text-xs text-[#68756F]">(qty {r.quantity})</span></div>
                  <div className="text-sm text-[#68756F]">{tr('ai.current')} {r.current_price} → {tr('ai.proposed')} {r.proposed_price} ({r.discount_percent}%)</div>
                  <div className="text-xs text-[#68756F] mt-1">{tr('ai.min')} {r.min_selling_price ?? '-'} / {tr('ai.max')} {r.max_selling_price ?? '-'} / {tr('ai.buying')} {r.buying_price ?? '-'}</div>
                  <div className="text-xs text-[#68756F] mt-1">{r.reason}</div>
                  <div className="text-xs mt-1"><span className="font-semibold">{tr('ai.guard')}</span> {r.validation}</div>
                </div>
                <button onClick={() => proposeDiscount(r)} className="px-3 py-2 rounded-lg bg-[#10231C] text-white text-sm font-semibold disabled:opacity-50" disabled={r.discount_percent === '0.00'}>{tr('ai.proposeApproval')}</button>
              </div>
            ))}
            {recommendations.length === 0 && !inventoryLoading && <div className="text-sm text-[#68756F]">{tr('ai.noStock')}</div>}
          </div>
          <div className="bg-white rounded-2xl border border-[#E2E4DF] p-6 md:p-8 space-y-4">
            <h3 className="text-base font-bold text-[#10231C]">{tr('ai.pricingActions')}</h3>
            {actions.map((a) => (
              <div key={a.id} className="border border-[#E2E4DF] rounded-xl p-4 flex flex-col md:flex-row md:items-center justify-between gap-3">
                <div>
                  <div className="font-semibold text-[#10231C]">Action #{a.id} • stock {a.stock_id} • {a.status}</div>
                  <div className="text-sm text-[#68756F]">{a.action_type} | {a.old_price ?? '-'} → {a.proposed_price ?? a.new_price ?? '-'} ({a.discount_percent ?? '0'}%)</div>
                  <div className="text-xs text-[#68756F] mt-1">{a.reason}</div>
                  {a.explanation && <div className="text-xs text-[#68756F] mt-1">{a.explanation}</div>}
                </div>
                <div className="flex gap-2">
                  {a.status === 'pending' && <button onClick={() => approveAction(a.id)} className="px-3 py-2 rounded-lg bg-[#287A59] text-white text-sm">{tr('ai.approve')}</button>}
                  {a.status === 'pending' && <button onClick={() => rejectAction(a.id)} className="px-3 py-2 rounded-lg border border-[#E2E4DF] text-sm">{tr('ai.reject')}</button>}
                  {a.status === 'applied' && <button onClick={() => restoreAction(a.id)} className="px-3 py-2 rounded-lg border border-[#E2E4DF] text-sm">{tr('ai.restore')}</button>}
                </div>
              </div>
            ))}
            {actions.length === 0 && !inventoryLoading && <div className="text-sm text-[#68756F]">{tr('ai.noActions')}</div>}
          </div>
        </div>
      )}
      {activeTab === 'preview' && (
        <div className="bg-white rounded-2xl border border-[#E2E4DF] overflow-hidden flex flex-col md:flex-row h-[min(560px,calc(100dvh-10rem))] min-h-[420px]">
          <div className="w-full md:w-72 p-5 border-r border-[#E2E4DF] bg-[#F7F6F1] space-y-4">
            <div>
              <h3 className="text-xs font-bold uppercase text-[#10231C]">{tr('ai.simulator')}</h3>
              <p className="text-[11px] text-[#68756F] mt-0.5">
                {tr('ai.simulatorDesc')}
              </p>
            </div>
            <div className="space-y-2">
              {(language === 'sw'
                ? [
                    'Habari, mnazo delivery Kinondoni?',
                    'Bei ya bidhaa yenu ni ngapi?',
                    'Naomba namba ya Lipa Namba.',
                    'Ni bidhaa gani zinakaribia kuisha?',
                    'Naweza kupata faida kiasi gani nikikubali punguzo hili?',
                    'Unafanya kazi saa ngapi?',
                    'Nambari yako ya simu ni gani?',
                    'Unaweza kunisaidia nini?',
                  ]
                : [
                    'Hello, do you deliver in Kinondoni?',
                    'How much are your products?',
                    'Please share your Lipa Namba number.',
                    'Which products are running low?',
                    'How much profit can I make if I accept this discount?',
                    'What are your working hours?',
                    'What is your phone number?',
                    'How can you help me?',
                  ]
              ).map((q) => (
                <button
                  key={q}
                  onClick={() => setSimInput(q)}
                  className="w-full text-left p-2 rounded-lg bg-white border border-[#E2E4DF] text-[11px] text-[#14201B] hover:bg-[#EAE8E0]"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>

          <div className="flex-1 flex flex-col">
            <div className="p-3 border-b border-[#E2E4DF] flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className={`w-2.5 h-2.5 rounded-full ${getStatusDotClass(providerStatus)} animate-pulse`} />
                <span className="text-xs font-bold text-[#10231C]">{tr('ai.testBot')} ({providerStatus?.provider || '—'})</span>
              </div>
              {providerStatus && !providerStatus?.configured && (
                <div className="text-xs text-red-600 flex items-center gap-1">
                  ⚠ {tr('ai.notConfigured')}
                </div>
              )}
              <button
                onClick={() => setSimMessages([])}
                className="text-[11px] text-[#68756F] flex items-center gap-1"
              >
                <RefreshCw className="w-3 h-3" /> {tr('ai.clear')}
              </button>
            </div>

            <div ref={scrollRef} className="flex-1 p-4 overflow-y-auto space-y-3">
              {simMessages.length === 0 && (
                <p className="text-xs text-center text-[#68756F] mt-10">
                  {tr('ai.typeToTest')}
                </p>
              )}
              {simMessages.map((msg, i) => (
                <div
                  key={i}
                  className={`flex ${msg.sender === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-md p-3 rounded-xl text-xs ${
                      msg.sender === 'user'
                        ? 'bg-[#10231C] text-white rounded-br-none'
                        : msg.error
                          ? 'bg-[#FEE2E2] border border-[#FCA5A5] text-[#991B1B] rounded-bl-none'
                          : 'bg-[#F7F6F1] border border-[#E2E4DF] text-[#14201B] rounded-bl-none'
                    }`}
                  >
                    <p>{msg.text}</p>
                    {msg.intent && (
                      <div className="mt-2 pt-1.5 border-t border-[#E2E4DF] text-[10px] text-[#287A59]">
                        {tr('ai.intent')}: <b>{msg.intent}</b> · {msg.latency}
                      </div>
                    )}
                    {msg.escalated && (
                      <div className="mt-2 pt-1.5 border-t border-[#F59E0B] text-[10px] text-[#991B1B] font-bold">
                        ⚠ {tr('ai.tab.rules')}
                      </div>
                    )}
                    {msg.data && Array.isArray(msg.data) && msg.data.length > 0 && (
                      <div className="mt-2 pt-2 border-t border-[#E2E4DF]">
                        <div className="text-[10px] text-[#68756F] mb-1">{tr('ai.toolResults')}</div>
                        {msg.data.map((d, di) => (
                          <div key={di} className="text-[10px] text-[#14201B] mb-1">
                            {d.ok ? '✓' : '✗'} {d.audit?.tool || 'tool'}
                            {d.error ? `: ${d.error}` : ''}
                          </div>
                        ))}
                      </div>
                    )}
                    {msg.pending_actions && msg.pending_actions.length > 0 && (
                      <div className="mt-2 pt-2 border-t border-[#FCA5A5]">
                        <div className="text-[10px] text-[#991B1B] font-bold mb-1">⚠ {tr('ai.approvalRequired')}</div>
                        {msg.pending_actions.map((a, ai) => (
                          <div key={ai} className="text-[10px] text-[#14201B] mb-1">
                            {a.data?.proposed_price ? `Propose ${a.audit?.tool}: ${a.data.old_price} → ${a.data.proposed_price}` : JSON.stringify(a).slice(0, 120)}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ))}
              {isSimTyping && (
                <div className="flex items-center gap-1.5 text-xs text-[#68756F]">
                  <Sparkles className="w-3.5 h-3.5 text-[#287A59] animate-spin" />
                  {tr('ai.thinking')}
                </div>
              )}
            </div>

            <form
              onSubmit={handleSimSend}
              className="p-3 border-t border-[#E2E4DF] flex items-center gap-2"
            >
              <input
                type="text"
                placeholder={tr('ai.typeQuestion')}
                value={simInput}
                onChange={(e) => setSimInput(e.target.value)}
                className="flex-1 p-2.5 text-xs rounded-xl border border-[#E2E4DF] bg-[#F7F6F1] focus:bg-white focus:outline-none"
              />
              <button
                type="submit"
                disabled={!simInput.trim() || isSimTyping}
                className="px-4 py-2.5 rounded-xl bg-[#287A59] text-white text-xs font-bold disabled:opacity-50 flex items-center gap-1"
              >
                {tr('ai.send')} <Send className="w-3.5 h-3.5" />
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

export default AiAgentPage;