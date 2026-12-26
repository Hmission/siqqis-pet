// dazhi_float_chat_core.js — 消息/存储/建议/收件箱
// dazhi_float_chat.js - 消息管理/输入/建议/群聊/发送
// 从 _partial_dazhi_float.html 拆分

  function saveMessagesToStorage(list) {
    try { sessionStorage.setItem(getMessagesKey(), JSON.stringify(list)); } catch (e) {}
  }
  function loadMessagesFromStorage() {
    try {
      var raw = sessionStorage.getItem(getMessagesKey());
      if (raw) {
        var list = JSON.parse(raw);
        if (Array.isArray(list) && list.length > 0) return list;
      }
    } catch (e) {}
    return [];
  }

  function stripThinkBlocks(text) {
    if (!text) return text;
    return text.replace(/<think>[\s\S]*?<\/think>/g, '').replace(/<think>[\s\S]*$/g, '').trim();
  }

  function addMsg(role, text, opts){
    opts = opts || {};
    // 先保存到存储
    var list = loadMessagesFromStorage();
    // 确保每条消息都有时间戳，保留 from_agent 信息（如果有）
    list.push({ role: role, content: text, from_agent: opts.from_agent || null, capability_notice: opts.capability_notice || null, ts: Date.now() });
    saveMessagesToStorage(list);
    // 重新渲染所有消息，确保按时间顺序显示
    renderMergedMessages(list, []);
  }

  function resolveCapabilityRoute(notice) {
    if (!notice || !notice.goto_route) return '';
    var route = String(notice.goto_route || '').trim();
    if (route.indexOf('/monitor/dazhi') !== 0) return route;
    var tabMap = {
      dazhi: 'dazhi',
      dispatch: 'dispatch',
      director: 'director',
      plumber: 'plumber',
      creative_assistant: 'creative'
    };
    var tab = tabMap[notice.agent_id || ''];
    if (!tab) return route;
    return route.split('#')[0] + '#' + tab;
  }

  function appendCapabilityNotice(parent, notice) {
    if (!parent || !notice || notice.allowed !== false) return;
    var resolvedRoute = resolveCapabilityRoute(notice);
    var noticeDiv = document.createElement('div');
    noticeDiv.className = 'dazhi-msg-capability-notice';
    noticeDiv.style.marginTop = '8px';
    noticeDiv.style.padding = '8px 10px';
    noticeDiv.style.borderRadius = '8px';
    noticeDiv.style.background = 'rgba(255, 236, 236, 0.92)';
    noticeDiv.style.border = '1px solid rgba(248, 113, 113, 0.35)';
    noticeDiv.style.color = '#991b1b';
    noticeDiv.style.fontSize = '12px';
    noticeDiv.style.lineHeight = '1.6';
    var messageDiv = document.createElement('div');
    messageDiv.textContent = notice.message || notice.reason_display || notice.reason_label || ('SIQQIS_CORE 能力包拦截：' + (notice.reason || 'unknown'));
    noticeDiv.appendChild(messageDiv);
    if (Array.isArray(notice.next_steps) && notice.next_steps.length) {
      var list = document.createElement('ul');
      list.style.margin = '6px 0 0 18px';
      list.style.padding = '0';
      notice.next_steps.forEach(function(step) {
        var li = document.createElement('li');
        li.textContent = step;
        li.style.margin = '2px 0';
        list.appendChild(li);
      });
      noticeDiv.appendChild(list);
    }
    if (resolvedRoute) {
      var actionsDiv = document.createElement('div');
      actionsDiv.style.marginTop = '8px';
      actionsDiv.style.display = 'flex';
      actionsDiv.style.alignItems = 'center';
      actionsDiv.style.gap = '8px';
      actionsDiv.style.flexWrap = 'wrap';
      var routeHint = document.createElement('span');
      routeHint.style.fontSize = '11px';
      routeHint.style.opacity = '0.9';
      routeHint.textContent = '建议入口：' + resolvedRoute;
      actionsDiv.appendChild(routeHint);
      var routeBtn = document.createElement('button');
      routeBtn.type = 'button';
      routeBtn.textContent = '立即前往';
      routeBtn.style.padding = '4px 10px';
      routeBtn.style.borderRadius = '999px';
      routeBtn.style.border = '1px solid rgba(190, 24, 93, 0.18)';
      routeBtn.style.background = '#fff';
      routeBtn.style.color = '#9f1239';
      routeBtn.style.fontSize = '11px';
      routeBtn.style.cursor = 'pointer';
      routeBtn.addEventListener('click', function() {
        window.location.href = resolvedRoute;
      });
      actionsDiv.appendChild(routeBtn);
      noticeDiv.appendChild(actionsDiv);
    }
    parent.appendChild(noticeDiv);
  }

  function renderMergedMessages(chatList, inboxList) {
    var merged = [];
    // 为每条消息生成时间戳，确保排序正确
    chatList.forEach(function(m, i) {
      // 如果消息没有ts，使用索引作为后备（但这种情况不应该发生）
      var ts = m.ts;
      if (!ts || ts === 0) {
        // 如果没有时间戳，尝试从消息顺序推断（不推荐，但作为后备）
        ts = Date.now() - (chatList.length - i) * 1000;
      }
      merged.push({ 
        type: 'chat', 
        role: m.role || 'user', 
        content: m.content || '', 
        from_agent: m.from_agent || null, // 保留 from_agent 信息
        capability_notice: m.capability_notice || null,
        sortAt: ts 
      });
    });
    (inboxList || []).forEach(function(m) {
      merged.push({
        type: 'dazhi_dm',
        message_id: m.message_id,
        from_user_id: m.from_user_id,
        from_username: m.from_username,
        polished_content: m.polished_content,
        created_at: m.created_at,
        read: m.read,
        sortAt: new Date(m.created_at || 0).getTime()
      });
    });
    // 按时间戳排序
    merged.sort(function(a, b) { 
      var tsA = a.sortAt || 0;
      var tsB = b.sortAt || 0;
      return tsA - tsB;
    });
    messagesEl.innerHTML = '';
    merged.forEach(function(m) {
      if (m.type === 'dazhi_dm') {
        var div = document.createElement('div');
        div.className = 'dazhi-msg dazhi-dm';
        div.innerHTML = '<span class="dazhi-dm-head">@' + (m.from_username || '') + ' 给你发送了消息</span><br>' + (m.polished_content || '');
        div.dataset.from_user_id = m.from_user_id || '';
        div.dataset.from_username = m.from_username || '';
        div.dataset.message_id = m.message_id || '';
        div.style.cursor = 'pointer';
        div.addEventListener('click', function() {
          var id = this.dataset.from_user_id;
          var name = this.dataset.from_username;
          var mid = this.dataset.message_id;
          if (mid) {
            fetch(window._apiOrigin() + '/api/dazhi/inbox/' + encodeURIComponent(mid) + '/read', { method: 'PUT', credentials: 'same-origin' }).catch(function(err){
              // 【修复】静默处理错误，不显示控制台错误
              console.debug('[大致] 标记已读失败:', err);
            });
          }
          if (id) {
            toUserIds = [id];
            toUsernames = [name || id];
            updateToUsersDisplay();
            inputEl.focus();
          }
        });
        messagesEl.appendChild(div);
      } else {
        // 普通聊天消息：确保正确设置角色和样式
        var d = document.createElement('div');
        var role = m.role || 'user';
        d.className = 'dazhi-msg ' + role;
        // 如果有 from_agent，显示发送者标签
        if (m.from_agent) {
          var fromLabel = document.createElement('div');
          fromLabel.className = 'dazhi-msg-from';
          var names = { dazhi: '大致', director: '导演', dispatch: '塔台', plumber: '管道工' };
          fromLabel.textContent = '【' + (names[m.from_agent] || m.from_agent) + '】';
          d.appendChild(fromLabel);
        }
        var content = document.createElement('div');
        content.className = 'dazhi-msg-content';
        content.textContent = stripThinkBlocks(m.content || '');
        d.appendChild(content);
        appendCapabilityNotice(d, m.capability_notice);
        messagesEl.appendChild(d);
      }
    });
    if (merged.length > 0) messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function fetchInboxAndMerge() {
    fetch(window._apiOrigin() + '/api/dazhi/inbox', { credentials: 'same-origin' }).then(function(r) {
      // 【修复】处理 401 错误：如果未登录，静默失败，不显示错误
      if (r.status === 401) {
        console.debug('[大致] 未登录，跳过收件箱加载');
        return { messages: [], unread_count: 0 };
      }
      if (!r.ok) return { messages: [], unread_count: 0 };
      return r.json();
    }).then(function(data) {
      var inboxList = data.messages || [];
      var unread = data.unread_count || 0;
      if (floatBtn) {
        var badge = floatBtn.querySelector('.dazhi-float-btn-badge');
        if (!badge) {
          badge = document.createElement('span');
          badge.className = 'dazhi-float-btn-badge';
          floatBtn.appendChild(badge);
        }
        badge.textContent = unread > 99 ? '99+' : unread;
        badge.style.display = unread > 0 ? 'flex' : 'none';
      }
      var chatList = loadMessagesFromStorage();
      // 确保所有消息都有时间戳（兼容旧数据）
      chatList.forEach(function(m) {
        if (!m.ts || m.ts === 0) {
          // 如果没有时间戳，使用当前时间（不理想，但比没有好）
          m.ts = Date.now();
        }
      });
      renderMergedMessages(chatList, inboxList);
    }).catch(function(err) {
      // 【修复】静默处理错误，不显示控制台错误
      console.debug('[大致] 收件箱加载失败:', err);
      renderMergedMessages(loadMessagesFromStorage(), []);
    });
  }

  (function restoreMessages() {
    renderMergedMessages(loadMessagesFromStorage(), []);
  })();

  function updateToUsersDisplay() {
    if (!toUsersEl) return;
    if (toUserIds.length === 0) {
      toUsersEl.style.display = 'none';
      toUsersEl.innerHTML = '';
      return;
    }
    toUsersEl.style.display = 'block';
    // 【修复】确保显示的是用户名，如果用户名为空，才显示 user_id
    var displayNames = toUsernames.map(function(name, idx) {
      return (name && name.trim()) ? name.trim() : (toUserIds[idx] || '');
    });
    toUsersEl.textContent = '发给：' + displayNames.join('、');
  }

  function getCurrentChatMode() {
    return (document.querySelector('.dazhi-chat-tab.active') || {}).getAttribute('data-mode') || 'single';
  }

  function hideSuggestions() {
    suggestEl.style.display = 'none';
    suggestEl.innerHTML = '';
  }

  function fetchSuggest(q) {
    var q_lower = (q || '').trim().toLowerCase();
    var chatMode = getCurrentChatMode();
    if (chatMode !== 'group') {
      hideSuggestions();
      return;
    }
    
    // 智能体列表（优先显示在最前面）
    var agents = [];
    var agentNames = {
      'dazhi': '大致',
      'director': '导演',
      'dispatch': '塔台',
      'plumber': '管道工'
    };
    
    // 如果是群聊模式，显示所有智能体（包括不在房间中的），但优先显示房间中的智能体
    // 大致作为总调度，应该参与群聊，负责管理和调度
    if (chatMode === 'group') {
      // 先添加房间中的智能体（优先显示，包含大致）
      if (window._dazhiCurrentRoomAgents) {
        var roomAgentsSet = new Set(window._dazhiCurrentRoomAgents);
        
        roomAgentsSet.forEach(function(agentId) {
          if (agentNames[agentId]) {
            var displayName = agentNames[agentId];
            // 如果有关键词，检查是否匹配
            if (!q_lower || displayName.toLowerCase().indexOf(q_lower) !== -1 || agentId.toLowerCase().indexOf(q_lower) !== -1) {
              agents.push({
                type: 'agent',
                agent_id: agentId,
                display_name: displayName,
                search_text: displayName + ' ' + agentId,
                in_room: true // 标记为房间中的智能体
              });
            }
          }
        });
      }
      
      // 再添加不在房间中的智能体（允许用户选择并自动加入，包含大致）
      Object.keys(agentNames).forEach(function(agentId) {
        // 跳过已经在房间中的智能体（避免重复）
        var alreadyAdded = agents.some(function(a) { return a.agent_id === agentId; });
        if (!alreadyAdded) {
          var displayName = agentNames[agentId];
          // 如果有关键词，检查是否匹配
          if (!q_lower || displayName.toLowerCase().indexOf(q_lower) !== -1 || agentId.toLowerCase().indexOf(q_lower) !== -1) {
            agents.push({
              type: 'agent',
              agent_id: agentId,
              display_name: displayName,
              search_text: displayName + ' ' + agentId,
              in_room: false // 标记为不在房间中的智能体
            });
          }
        }
      });
    }
    
    // 获取用户列表
    var url = (window._apiOrigin ? window._apiOrigin() : '') + '/api/dazhi/users/suggest?q=' + encodeURIComponent(q || '');
    fetch(url, { credentials: 'same-origin' }).then(function(r) {
      // 【修复】处理 401 错误：如果未登录，静默失败，不显示下拉列表
      if (r.status === 401) {
        console.debug('[大致] 未登录，跳过用户联想');
        // 即使未登录，也显示智能体列表
        renderSuggestions(agents, []);
        return;
      }
      if (!r.ok) {
        // 即使API失败，也显示智能体列表
        renderSuggestions(agents, []);
        return [];
      }
      return r.json();
    }).then(function(users) {
      if (!Array.isArray(users)) {
        users = [];
      }
      // 渲染建议列表：智能体在前，用户在后
      renderSuggestions(agents, users);
    }).catch(function(err) {
      // 【修复】静默处理错误，即使出错也显示智能体列表
      console.debug('[大致] 用户联想失败:', err);
      renderSuggestions(agents, []);
    });
    
    // 渲染建议列表的函数
    function renderSuggestions(agentList, userList) {
      var allItems = agentList.concat(userList.map(function(u) {
        return {
          type: 'user',
          user_id: u.user_id || '',
          username: (u.username && u.username.trim()) ? u.username.trim() : (u.user_id || ''),
          display_name: (u.username && u.username.trim()) ? u.username.trim() : (u.user_id || '')
        };
      }));
      
      if (allItems.length === 0) {
        hideSuggestions();
        return;
      }
      
      suggestEl.innerHTML = '';
      allItems.forEach(function(item, i) {
        var div = document.createElement('div');
        div.className = 'dazhi-at-suggest-item' + (i === 0 ? ' selected' : '');
        
        // 显示名称（智能体显示中文名，用户显示用户名）
        div.textContent = item.display_name;
        
        // 设置数据属性
        if (item.type === 'agent') {
          div.dataset.type = 'agent';
          div.dataset.agentId = item.agent_id;
          div.dataset.displayName = item.display_name;
        } else {
          div.dataset.type = 'user';
          div.dataset.userId = item.user_id || '';
          div.dataset.username = item.username || '';
        }
        
        // 点击事件处理
        div.addEventListener('click', function() {
          if (this.dataset.type === 'agent') {
            // 智能体：在输入框中插入 @中文名
            var agentId = this.dataset.agentId;
            var displayName = this.dataset.displayName;
            var currentValue = inputEl.value || '';
            var atIdx = currentValue.lastIndexOf('@');
            if (atIdx !== -1) {
              // 替换 @ 后面的内容
              var beforeAt = currentValue.substring(0, atIdx);
              var afterAt = currentValue.substring(atIdx);
              // 找到 @ 后第一个空格或行尾
              var spaceIdx = afterAt.indexOf(' ');
              if (spaceIdx === -1) {
                spaceIdx = afterAt.length;
              }
              inputEl.value = beforeAt + '@' + displayName + ' ' + currentValue.substring(atIdx + spaceIdx + 1);
            } else {
              // 如果没有 @，直接添加
              inputEl.value = currentValue + '@' + displayName + ' ';
            }
            inputEl.focus();
            // 移动光标到末尾
            inputEl.setSelectionRange(inputEl.value.length, inputEl.value.length);
          } else {
            // 用户：添加到收件人列表（私信功能）
            var id = this.dataset.userId;
            var name = this.dataset.username;
            if (id && toUserIds.indexOf(id) === -1) {
              toUserIds.push(id);
              toUsernames.push(name || id);
              updateToUsersDisplay();
            }
          }
          hideSuggestions();
          inputEl.focus();
        });
        
        suggestEl.appendChild(div);
      });
      suggestEl.style.display = 'block';
      suggestSelected = 0;
    }
  }

