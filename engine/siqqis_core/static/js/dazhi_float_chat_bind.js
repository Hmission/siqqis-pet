// dazhi_float_chat_bind.js — 输入框键盘与发送按钮

  inputEl.addEventListener('input', function() {
    if (getCurrentChatMode() !== 'group') {
      hideSuggestions();
      return;
    }
    var val = inputEl.value || '';
    var atIdx = val.lastIndexOf('@');
    if (atIdx === -1) {
      hideSuggestions();
      return;
    }
    var q = val.slice(atIdx + 1).trim().split(/\s/)[0] || '';
    clearTimeout(suggestTimer);
    suggestTimer = setTimeout(function() { fetchSuggest(q); }, 200);
  });
  inputEl.addEventListener('keydown', function(e) {
    // 处理上下箭头键选择建议项
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (suggestEl.style.display !== 'none' && suggestEl.children.length) {
        e.preventDefault();
        var items = Array.from(suggestEl.querySelectorAll('.dazhi-at-suggest-item'));
        var currentSelected = suggestEl.querySelector('.dazhi-at-suggest-item.selected');
        var currentIdx = currentSelected ? items.indexOf(currentSelected) : -1;
        
        if (e.key === 'ArrowDown') {
          var nextIdx = currentIdx < items.length - 1 ? currentIdx + 1 : 0;
          if (currentSelected) currentSelected.classList.remove('selected');
          items[nextIdx].classList.add('selected');
          items[nextIdx].scrollIntoView({ block: 'nearest' });
          suggestSelected = nextIdx;
        } else if (e.key === 'ArrowUp') {
          var prevIdx = currentIdx > 0 ? currentIdx - 1 : items.length - 1;
          if (currentSelected) currentSelected.classList.remove('selected');
          items[prevIdx].classList.add('selected');
          items[prevIdx].scrollIntoView({ block: 'nearest' });
          suggestSelected = prevIdx;
        }
        return;
      }
    }
    
    if (e.key === 'Enter') {
      // 【修复】多行输入框：Ctrl+Enter 或 Cmd+Enter 发送，单独 Enter 换行
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        if (suggestEl.style.display !== 'none' && suggestEl.children.length) {
          var sel = suggestEl.querySelector('.dazhi-at-suggest-item.selected');
          if (sel) sel.click();
          return;
        }
        send();
        return;
      }
      // 如果下拉列表打开，Enter 选择第一项
      if (suggestEl.style.display !== 'none' && suggestEl.children.length) {
        var sel = suggestEl.querySelector('.dazhi-at-suggest-item.selected');
        if (sel) sel.click();
        e.preventDefault();
        return;
      }
      // 否则 Enter 正常换行（不发送）
    }
    if (e.key === 'Escape') {
      hideSuggestions();
    }
  });
  
  // 【新增】语音输入按钮（预留，待接入音频输入能力）
  sendBtn.addEventListener('click', send);
