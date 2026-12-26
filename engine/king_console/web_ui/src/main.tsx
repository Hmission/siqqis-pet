/**
 * 硅炁控制台 — React 入口
 * 挂载到 #app，并调用 VoiceIO.attachToWindow()
 */
import React from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { App } from './App';
import { attachToWindow } from './voice/VoiceIO';

const container = document.getElementById('app');
if (!container) {
  throw new Error('Root element #app not found');
}

attachToWindow();

const root = createRoot(container);
root.render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>
);
