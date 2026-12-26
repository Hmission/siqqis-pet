import React, { useState, useEffect, useRef } from 'react';
import { RoadWorkspaceTab } from './RoadDiseasePage/RoadWorkspaceTab';

type RoadTab = 'workspace' | 'annotation' | 'onion-kg';

interface TabConfig {
  key: RoadTab;
  label: string;
  icon: string;
}

interface WsNotification {
  type: string;
  payload: Record<string, unknown>;
  timestamp: number;
}

const TABS: TabConfig[] = [
  { key: 'workspace', label: '工作间', icon: '🏗️' },
  { key: 'annotation', label: '病害标注', icon: '🔬' },
  { key: 'onion-kg', label: '洋葱图谱', icon: '🧅' },
];

/** Phase 7: WebSocket 事件中文标签 */
const EVENT_LABELS: Record<string, string> = {
  inspection_created: '新巡检任务',
  annotation_submitted: '标注已提交',
  pci_updated: 'PCI 已更新',
  detection_confirmed: '检测已确认',
};

export const RoadDiseasePage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<RoadTab>('workspace');
  const [wsNotifications, setWsNotifications] = useState<WsNotification[]>([]);
  const [wsConnected, setWsConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);

  // ── Phase 7: WebSocket 实时推送连接 ──
  useEffect(() => {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/api/road/ws`;

    let reconnectTimer: ReturnType<typeof setTimeout>;
    let heartbeatTimer: ReturnType<typeof setInterval>;

    const connect = () => {
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = () => {
        setWsConnected(true);
        // 订阅事件
        ws.send(JSON.stringify({ type: 'subscribe' }));
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type && msg.type !== 'heartbeat_ack' && msg.type !== 'subscribed') {
            setWsNotifications((prev) => [
              { type: msg.type, payload: msg.payload || {}, timestamp: Date.now() },
              ...prev.slice(0, 9),
            ]);
          }
        } catch {
          // 忽略非 JSON 消息
        }
      };

      ws.onclose = () => {
        setWsConnected(false);
        // 5 秒后自动重连
        reconnectTimer = setTimeout(connect, 5000);
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connect();

    // 心跳保活（30s）
    heartbeatTimer = setInterval(() => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'heartbeat' }));
      }
    }, 30000);

    return () => {
      clearTimeout(reconnectTimer);
      clearInterval(heartbeatTimer);
      wsRef.current?.close();
    };
  }, []);

  const renderTabContent = () => {
    switch (activeTab) {
      case 'workspace':
        return <RoadWorkspaceTab />;
      case 'annotation':
        return <RoadAnnotationPlaceholder />;
      case 'onion-kg':
        return <RoadOnionKGPlaceholder />;
      default:
        return null;
    }
  };

  return (
    <div className="road-disease-page">
      {/* 顶部标题栏 */}
      <header className="road-disease-header">
        <div className="road-disease-title">
          <span className="road-disease-icon">🛣️</span>
          <h1>道路病害治理智能中台</h1>
          {/* Phase 7: WebSocket 连接状态 */}
          <span
            className={`ws-status-dot ${wsConnected ? 'connected' : 'disconnected'}`}
            title={wsConnected ? '实时推送已连接' : '实时推送断开'}
          />
        </div>
        <nav className="road-disease-breadcrumb">
          <span>治理中心</span>
          <span className="breadcrumb-sep">/</span>
          <span className="breadcrumb-current">道路病害治理</span>
        </nav>
      </header>

      {/* 三Tab切换栏 */}
      <nav className="road-disease-tabs">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            className={`road-tab-btn ${activeTab === tab.key ? 'active' : ''}`}
            onClick={() => setActiveTab(tab.key)}
          >
            <span className="tab-icon">{tab.icon}</span>
            <span className="tab-label">{tab.label}</span>
          </button>
        ))}
        <div className="road-tab-indicator" style={{ 
          transform: `translateX(${TABS.findIndex(t => t.key === activeTab) * 100}%)` 
        }} />
      </nav>

      {/* Tab内容区 */}
      <main className="road-disease-content">
        {renderTabContent()}
      </main>

      {/* 底部状态栏 */}
      <footer className="road-disease-footer">
        <span>道路病害知识图谱治理平台 v0.2.0</span>
        <span>基于 JTG 5210-2018 公路技术状况评定标准</span>
      </footer>
    </div>
  );
};

// ============ 占位组件（Phase 2-3 实现） ============

const RoadAnnotationPlaceholder: React.FC = () => (
  <div className="road-placeholder">
    <div className="placeholder-icon">🔬</div>
    <h2>病害标注</h2>
    <p>路面影像画布 · AI预标注 · 人工复核 · JTG 5210 病害分类</p>
    <p className="placeholder-hint">（Phase 2 实现）</p>
  </div>
);

const RoadOnionKGPlaceholder: React.FC = () => (
  <div className="road-placeholder">
    <div className="placeholder-icon">🧅</div>
    <h2>洋葱图谱</h2>
    <p>六面环导航 · 剥洋葱下钻 · 病害归因 · 养护方案推荐</p>
    <p className="placeholder-hint">（Phase 3 实现）</p>
  </div>
);

export default RoadDiseasePage;
