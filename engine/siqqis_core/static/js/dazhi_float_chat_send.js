// dazhi_float_chat_send.js — 解析 @ / 发送 / 流式

  // 解析@提及：提取消息中的@导演、@塔台等
  function parseMentions(message) {
    var mentions = [];
    // 中文名称映射（大致作为总调度，应该参与群聊）
    var chineseMentions = {
      '导演': 'director',
      '塔台': 'dispatch',
      '管道工': 'plumber',
      '大致': 'dazhi'
    };
    // 英文ID映射
    var englishMentions = ['director', 'dispatch', 'plumber', 'dazhi'];
    
    // 匹配 @中文名称 或 @英文ID
    var mentionPattern = /@([\u4e00-\u9fa5]+|[a-zA-Z_][a-zA-Z0-9_]*)/g;
    var match;
    while ((match = mentionPattern.exec(message)) !== null) {
      var mentionText = match[1];
      // 先检查中文名称
      if (chineseMentions[mentionText]) {
        var agentId = chineseMentions[mentionText];
        if (mentions.indexOf(agentId) === -1) {
          mentions.push(agentId);
        }
      }
      // 再检查英文ID
      else if (englishMentions.indexOf(mentionText.toLowerCase()) !== -1) {
        var agentId = mentionText.toLowerCase();
        if (mentions.indexOf(agentId) === -1) {
          mentions.push(agentId);
        }
      }
    }
    return mentions;
  }

  function send(){
    var message = (inputEl.value || '').trim();
    if (!message) return;
    var chatMode = getCurrentChatMode();
    var sendToIds = toUserIds.slice();
    var sendToNames = toUsernames.slice();
    inputEl.value = '';
    if (chatMode !== 'group' && sendToIds.length > 0) {
      toUserIds = [];
      toUsernames = [];
      updateToUsersDisplay();
      sendToIds = [];
      sendToNames = [];
    } else if (sendToIds.length > 0) {
      toUserIds = [];
      toUsernames = [];
      updateToUsersDisplay();
    }
    addMsg('user', message);
    sendBtn.disabled = true;

    if (sendToIds.length > 0) {
      fetch(window._apiOrigin() + '/api/dazhi/send-to-user', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ to_user_ids: sendToIds, content: message })
      }).then(function(r) { return r.json(); }).then(function(data) {
        if (data && data.success) {
          addMsg('assistant', (data.message || '已通过大致润色转给 ' + sendToNames.join('、') + '。'));
        } else {
          addMsg('assistant', data && data.message ? data.message : '这话俺没递过去，您点下重试再试试。');
        }
      }).catch(function() {
        addMsg('assistant', '这话俺没递过去，您点下重试再试试。');
      }).finally(function() { sendBtn.disabled = false; });
      return;
    }

    var payload = { session_id: sessionId, message: message };
    if (window.getDazhiStructuredContext) {
      var structuredContext = window.getDazhiStructuredContext();
      if (structuredContext && structuredContext.page_context) payload.page_context = structuredContext.page_context;
      if (structuredContext && structuredContext.session_context) payload.session_context = structuredContext.session_context;
    }
    if (chatMode !== 'group') {
      payload.target_agent = 'dazhi';
    }
    
    // 群聊模式：解析@提及或使用下拉框选择
    if (chatMode === 'group') {
      if (window._dazhiCurrentRoomId) payload.room_id = window._dazhiCurrentRoomId;
      
      // 优先级1：解析@提及（群聊模式下，包含大致）
      var mentions = parseMentions(message);
      // 大致作为总调度，应该参与群聊
      if (mentions.length > 0) {
        payload.target_agents = mentions;
        console.log('[大致] 检测到@提及:', mentions);
      } else {
        // 优先级2：使用下拉框选择
        var targetSelect = document.getElementById('dazhi-target-agent');
        var targetValue = targetSelect ? targetSelect.value : 'auto';
        if (targetValue && targetValue !== 'auto') {
          payload.target_agents = [targetValue];
          console.log('[大致] 使用下拉框选择:', targetValue);
        }
        // 优先级3：如果没有指定，后端会使用意图路由（auto模式）
      }
    }

    function doSend() {
      console.log('[大致] 发送', payload);
      fetch(window._apiOrigin() + '/api/dazhi/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(function(r){
      console.log('[大致] 响应 status', r.status, r.statusText);
      var ct = (r.headers.get('Content-Type') || '').toLowerCase();
      if (ct.indexOf('event-stream') !== -1 && r.ok) {
        // 支持多个智能体同时流式回复：为每个智能体维护独立的流式div
        var streamDivs = {}; // agent_id -> streamDiv
        var agentFullContent = {}; // agent_id -> full content
        var agentDone = {}; // agent_id -> done flag
        var agentSaved = {}; // agent_id -> 是否已保存到存储（避免重复保存）
        var agentCapabilityNotice = {}; // agent_id -> capability notice
        var buf = ''; // 用于缓冲不完整的行
        function processLine(line) {
          if (line.indexOf('data: ') !== 0) return;
          var dataStr = line.slice(6).trim();
          if (!dataStr || dataStr === '[DONE]') return;
          try {
            var j = JSON.parse(dataStr);
            var agentId = j.from_agent || 'dazhi'; // 默认使用大致
            
            // 初始化智能体的状态（如果还没有）
            if (!agentFullContent[agentId]) {
              agentFullContent[agentId] = '';
              agentDone[agentId] = false;
              agentSaved[agentId] = false;
            }
            if (j.capability_notice) {
              agentCapabilityNotice[agentId] = j.capability_notice;
            }
            
            // 处理流式内容（content字段）- 只更新显示，不保存
            if (j.content) { 
              agentFullContent[agentId] += j.content; 
              // 如果流式div还没创建，现在创建它
              if (!streamDivs[agentId]) {
                var streamDiv = document.createElement('div');
                streamDiv.className = 'dazhi-msg assistant';
                streamDiv.setAttribute('data-agent-id', agentId); // 标记智能体ID
                streamDiv.setAttribute('data-streaming', 'true'); // 标记为流式显示中
                // 添加发送者标签
                var fromLabel = document.createElement('div');
                fromLabel.className = 'dazhi-msg-from';
                var names = { dazhi: '大致', director: '导演', dispatch: '塔台', plumber: '管道工' };
                fromLabel.textContent = '【' + (names[agentId] || agentId) + '】';
                streamDiv.appendChild(fromLabel);
                var contentDiv = document.createElement('div');
                contentDiv.className = 'dazhi-msg-content';
                streamDiv.appendChild(contentDiv);
                appendCapabilityNotice(streamDiv, agentCapabilityNotice[agentId]);
                messagesEl.appendChild(streamDiv);
                streamDivs[agentId] = streamDiv;
              }
              // 更新内容div的文本（只更新显示，不保存）
              var contentDiv = streamDivs[agentId].querySelector('.dazhi-msg-content');
              if (contentDiv) {
                contentDiv.textContent = stripThinkBlocks(agentFullContent[agentId]);
              }
              messagesEl.scrollTop = messagesEl.scrollHeight; 
            }
            // 处理完整回复（reply_text字段，用于非流式响应或最终结果）
            if (j.reply_text !== undefined && !j.content) {
              console.log('[大致] DEBUG: 收到完整回复 (reply_text):', j.reply_text?.substring(0, 100), 'from_agent:', agentId);
              // 如果只有reply_text没有content，说明是完整回复（非流式）
              agentFullContent[agentId] = stripThinkBlocks(j.reply_text);
              // 如果流式div还没创建，现在创建它
              if (!streamDivs[agentId]) {
                var streamDiv = document.createElement('div');
                streamDiv.className = 'dazhi-msg assistant';
                streamDiv.setAttribute('data-agent-id', agentId);
                var fromLabel = document.createElement('div');
                fromLabel.className = 'dazhi-msg-from';
                var names = { dazhi: '大致', director: '导演', dispatch: '塔台', plumber: '管道工' };
                fromLabel.textContent = '【' + (names[agentId] || agentId) + '】';
                streamDiv.appendChild(fromLabel);
                var contentDiv = document.createElement('div');
                contentDiv.className = 'dazhi-msg-content';
                contentDiv.textContent = agentFullContent[agentId];
                streamDiv.appendChild(contentDiv);
                appendCapabilityNotice(streamDiv, agentCapabilityNotice[agentId]);
                messagesEl.appendChild(streamDiv);
                streamDivs[agentId] = streamDiv;
                messagesEl.scrollTop = messagesEl.scrollHeight;
              } else {
                // 如果流式div已存在，更新内容
                var contentDiv = streamDivs[agentId].querySelector('.dazhi-msg-content');
                if (contentDiv) {
                  contentDiv.textContent = agentFullContent[agentId];
                }
                var existingNotice = streamDivs[agentId].querySelector('.dazhi-msg-capability-notice');
                if (!existingNotice && agentCapabilityNotice[agentId]) {
                  appendCapabilityNotice(streamDivs[agentId], agentCapabilityNotice[agentId]);
                }
                messagesEl.scrollTop = messagesEl.scrollHeight;
              }
            }
            if (j.done !== undefined) {
              // 无论是 done=true 还是 done=false，都表示该智能体已完成
              console.log('[大致] DEBUG: 收到 done 信号, done:', j.done, 'reply_text:', j.reply_text?.substring(0, 100), 'from_agent:', agentId);
              // 标记该智能体已完成
              agentDone[agentId] = true;
              
              // 如果done时reply_text存在，使用reply_text（优先级高于content）
              if (j.reply_text !== undefined) {
                agentFullContent[agentId] = stripThinkBlocks(j.reply_text);
                console.log('[大致] DEBUG: 使用 reply_text, full 长度:', agentFullContent[agentId]?.length);
              }
              
              // 更新流式div的最终内容（如果还在显示）
              if (streamDivs[agentId] && streamDivs[agentId].parentNode) {
                var contentDiv = streamDivs[agentId].querySelector('.dazhi-msg-content');
                if (contentDiv) {
                  contentDiv.textContent = agentFullContent[agentId];
                }
                // 移除流式标记，表示已完成
                streamDivs[agentId].removeAttribute('data-streaming');
              }
              
              // 保存该智能体的消息（只保存一次，避免重复）
              // 重要：只有在最后一个智能体完成时（done=true）才保存，避免保存不完整的消息
              if (j.done === true && !agentSaved[agentId]) {
                var list = loadMessagesFromStorage();
                var full = agentFullContent[agentId];
                console.log('[大致] DEBUG: 准备保存消息（最后完成）, agentId:', agentId, 'full 长度:', full?.length, 'full 内容:', full?.substring(0, 100));
                if (full && full.trim()) {
                  // 检查是否已经保存过（避免重复保存）- 基于智能体ID和时间戳
                  var alreadySaved = list.some(function(msg) {
                    return msg.role === 'assistant' && 
                           msg.from_agent === agentId && 
                           Math.abs((msg.ts || 0) - Date.now()) < 5000; // 5秒内的消息认为是同一条
                  });
                  if (!alreadySaved) {
                    console.log('[大致] DEBUG: 保存助手消息, from_agent:', agentId);
                    list.push({ role: 'assistant', content: full.trim(), from_agent: agentId, capability_notice: agentCapabilityNotice[agentId] || null, ts: Date.now() });
                    saveMessagesToStorage(list);
                    agentSaved[agentId] = true;
                  } else {
                    console.log('[大致] DEBUG: 消息已存在，跳过保存, from_agent:', agentId);
                    agentSaved[agentId] = true; // 标记为已保存，避免后续重复检查
                  }
                }
              } else if (j.done === false) {
                // 单个智能体完成但未全部完成时，不保存，只更新流式div显示
                console.log('[大致] DEBUG: 智能体完成但未全部完成，不保存，保持流式显示, agentId:', agentId);
              } else if (agentSaved[agentId]) {
                console.log('[大致] DEBUG: 消息已保存过，跳过, from_agent:', agentId);
              }
              
              // 只有在最后一个智能体完成时（done=true），才重新渲染整个消息列表
              // 这样可以避免在流式过程中清空流式div
              if (j.done === true) {
                console.log('[大致] DEBUG: 所有智能体完成，重新渲染消息列表');
                // 先保存所有已完成但未保存的智能体消息
                for (var aid in agentFullContent) {
                  if (!agentSaved[aid] && agentDone[aid] && agentFullContent[aid] && agentFullContent[aid].trim()) {
                    var list = loadMessagesFromStorage();
                    var alreadySaved = list.some(function(msg) {
                      return msg.role === 'assistant' && 
                             msg.from_agent === aid && 
                             Math.abs((msg.ts || 0) - Date.now()) < 5000;
                    });
                    if (!alreadySaved) {
                      list.push({ role: 'assistant', content: agentFullContent[aid].trim(), from_agent: aid, capability_notice: agentCapabilityNotice[aid] || null, ts: Date.now() });
                      saveMessagesToStorage(list);
                      agentSaved[aid] = true;
                      console.log('[大致] DEBUG: 补保存智能体消息, from_agent:', aid);
                    }
                  }
                }
                var finalList = loadMessagesFromStorage();
                renderMergedMessages(finalList, []);
              } else {
                // 单个智能体完成时，不重新渲染，保持流式div显示
                console.log('[大致] DEBUG: 智能体完成但未全部完成，保持流式显示, agentId:', agentId);
              }
              
              // 处理动作（导航、打开任务管理器、加入智能体等）- 只在最后一个完成的智能体时执行
              if (j.done === true) {
                if (j.navigate_route) {
                  // V06-03: 禁止从创编页面自动跳转，避免打断创作流程
                  var _curPath = (window.location && window.location.pathname) || '';
                  if (_curPath.indexOf('/creative/') !== 0 && _curPath !== j.navigate_route) {
                    console.log('[大致] 即将跳转:', j.navigate_route);
                    window.location.href = j.navigate_route;
                  } else {
                    console.log('[大致] 跳转已拦截（当前在创编页或已在目标页）:', _curPath, '→', j.navigate_route);
                  }
                }
                if (j.action === 'open_task_manager') { console.log('[大致] 打开任务管理窗口'); openUnifiedTaskManagerWindow(); }
                if (j.action === 'join_agent' && j.action_params && j.action_params.agent) {
                  var agentToJoin = j.action_params.agent; // 定义 agentToJoin 变量
                  console.log('[大致] ========== 流式响应：加入智能体到群聊 ==========');
                  console.log('[大致] agentToJoin:', agentToJoin);
                  console.log('[大致] 当前房间ID:', window._dazhiCurrentRoomId);
                  console.log('[大致] 当前agents:', window._dazhiCurrentRoomAgents);
                  
                  // 立即显示群聊tab并切换到群聊模式（如果当前是单聊）
                  var activeTab = document.querySelector('.dazhi-chat-tab.active');
                  var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
                  console.log('[大致] 当前模式:', currentMode);
                  if (currentMode === 'single') {
                    console.log('[大致] 当前是单聊模式，立即显示群聊tab并切换');
                    // 先显示tab
                    var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
                    if (groupTab) {
                      if (window.showGroupTab) window.showGroupTab(); // 使用统一函数，会自动隐藏+号按钮
                      // 等待一下确保DOM更新后再点击
                      setTimeout(function() {
                        console.log('[大致] 点击群聊tab');
                        groupTab.click();
                        // 验证是否切换成功
                        setTimeout(function() {
                          var newActiveTab = document.querySelector('.dazhi-chat-tab.active');
                          var newMode = newActiveTab ? newActiveTab.getAttribute('data-mode') : 'single';
                          console.log('[大致] 切换后模式:', newMode);
                          if (newMode !== 'group') {
                            console.error('[大致] 切换失败，强制切换');
                            // 强制切换
                            document.querySelectorAll('.dazhi-chat-tab').forEach(function(t) { t.classList.remove('active'); });
                            groupTab.classList.add('active');
                            if (panel) panel.setAttribute('data-chat-mode', 'group');
                            // 触发切换逻辑
                            var mode = 'group';
                            var targetRow = document.getElementById('dazhi-target-row');
                            var permHint = document.getElementById('dazhi-permissions-hint');
                            if (targetRow) targetRow.style.display = 'none';
                            if (permHint) permHint.style.display = 'block';
                            var menuBtn = document.getElementById('dazhi-panel-menu-btn');
                            var membersEl = document.getElementById('dazhi-header-members');
                            if (menuBtn) menuBtn.style.display = 'block';
                            if (membersEl) membersEl.style.display = 'flex';
                            messagesEl.innerHTML = '';
                            var chatList = loadMessagesFromStorage();
                            renderMergedMessages(chatList, []);
                          }
                        }, 100);
                      }, 50);
                    } else {
                      console.error('[大致] 群聊tab元素未找到');
                    }
                  }
                  
                  // 获取或创建当前房间
                  function doJoinAgent() {
                    console.log('[大致] doJoinAgent 执行，当前房间ID:', window._dazhiCurrentRoomId);
                    if (!window._dazhiCurrentRoomId) {
                      console.log('[大致] 没有房间ID，先获取或创建房间');
                      // 先获取或创建房间（GET接口会自动创建）
                      fetch(window._apiOrigin() + '/api/dazhi/room/current').then(function(r) {
                        if (r.ok) {
                          return r.json();
                        }
                        return null;
                      }).then(function(room) {
                        if (room && room.room_id) {
                          console.log('[大致] 获取房间成功:', room);
                          window._dazhiCurrentRoomId = room.room_id;
                          window._dazhiCurrentRoomAgents = room.agents || [];
                          if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
                          console.log('[大致] 房间agents:', window._dazhiCurrentRoomAgents);
                          // 如果房间有agents，显示群聊tab
                          if (room.agents && room.agents.length > 0) {
                            console.log('[大致] 房间已有agents，显示群聊tab');
                            // 显示群聊tab
                            if (window.showGroupTab) window.showGroupTab(); // 使用统一函数，会自动隐藏+号按钮
                            var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
                            if (groupTab) {
                              console.log('[大致] 群聊tab已显示');
                              // 如果当前是单聊模式，切换到群聊模式
                              var activeTab = document.querySelector('.dazhi-chat-tab.active');
                              var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
                              if (currentMode === 'single') {
                                console.log('[大致] 切换到群聊模式');
                                setTimeout(function() {
                                  groupTab.click();
                                  // 验证切换
                                  setTimeout(function() {
                                    var newActiveTab = document.querySelector('.dazhi-chat-tab.active');
                                    var newMode = newActiveTab ? newActiveTab.getAttribute('data-mode') : 'single';
                                    console.log('[大致] 切换后模式:', newMode);
                                  }, 100);
                                }, 50);
                              }
                            }
                            // 更新header成员显示
                            if (typeof updateHeaderMembers === 'function') updateHeaderMembers();
                            if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
                          }
                          // 调用加入接口
                          fetch(window._apiOrigin() + '/api/dazhi/room/' + encodeURIComponent(window._dazhiCurrentRoomId) + '/join', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ agent: agentToJoin })
                          }).then(function(r2) {
                            if (r2.ok) {
                              return r2.json();
                            }
                            return null;
                          }).then(function(roomData) {
                            console.log('[大致] 加入接口返回:', roomData);
                            if (roomData && roomData.agents) {
                              window._dazhiCurrentRoomAgents = roomData.agents || [];
                            } else {
                              window._dazhiCurrentRoomAgents = (window._dazhiCurrentRoomAgents || []).concat([agentToJoin]);
                            }
                            if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
                            console.log('[大致] 更新后的agents:', window._dazhiCurrentRoomAgents);
                            
                            // 清除手动关闭标记（用户重新加入了智能体，下次刷新应该自动恢复）
                            if (window.clearGroupChatManuallyClosed) window.clearGroupChatManuallyClosed();
                            console.log('[大致] 已清除手动关闭标记，下次刷新会自动恢复群聊');
                            
                            // 显示群聊tab（如果还没显示）
                            if (window.showGroupTab) window.showGroupTab(); // 使用统一函数，会自动隐藏+号按钮
                            var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
                            if (groupTab) {
                              console.log('[大致] 群聊tab已显示');
                              // 如果当前是单聊模式，切换到群聊模式
                              var activeTab = document.querySelector('.dazhi-chat-tab.active');
                              var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
                              if (currentMode === 'single') {
                                console.log('[大致] 切换到群聊模式');
                                setTimeout(function() {
                                  groupTab.click();
                                  // 验证切换
                                  setTimeout(function() {
                                    var newActiveTab = document.querySelector('.dazhi-chat-tab.active');
                                    var newMode = newActiveTab ? newActiveTab.getAttribute('data-mode') : 'single';
                                    console.log('[大致] 切换后模式:', newMode);
                                    if (newMode !== 'group') {
                                      console.error('[大致] 切换失败，强制切换');
                                      // 强制切换
                                      document.querySelectorAll('.dazhi-chat-tab').forEach(function(t) { t.classList.remove('active'); });
                                      groupTab.classList.add('active');
                                      if (panel) panel.setAttribute('data-chat-mode', 'group');
                                      var targetRow = document.getElementById('dazhi-target-row');
                                      var permHint = document.getElementById('dazhi-permissions-hint');
                                      if (targetRow) targetRow.style.display = 'none';
                                      if (permHint) permHint.style.display = 'block';
                                      var menuBtn = document.getElementById('dazhi-panel-menu-btn');
                                      var membersEl = document.getElementById('dazhi-header-members');
                                      if (menuBtn) menuBtn.style.display = 'block';
                                      if (membersEl) membersEl.style.display = 'flex';
                                      messagesEl.innerHTML = '';
                                      var chatList = loadMessagesFromStorage();
                                      renderMergedMessages(chatList, []);
                                    }
                                  }, 100);
                                }, 50);
                              }
                            }
                            // 更新header成员显示
                            if (typeof updateHeaderMembers === 'function') {
                              console.log('[大致] 调用updateHeaderMembers');
                              updateHeaderMembers();
                            }
                            // 刷新房间列表
                            if (typeof fetchGroupRoomAndList === 'function') {
                              console.log('[大致] 调用fetchGroupRoomAndList');
                              fetchGroupRoomAndList();
                            }
                          }).catch(function(err) {
                            console.error('[大致] 加入智能体失败:', err);
                          });
                        }
                      }).catch(function(err) {
                        console.error('[大致] 获取房间失败:', err);
                      });
                    } else {
                      // 已有房间ID，先获取房间信息确保agents是最新的
                      console.log('[大致] 已有房间ID，先获取房间信息');
                      fetch(window._apiOrigin() + '/api/dazhi/room/current').then(function(r) {
                        if (r.ok) {
                          return r.json();
                        }
                        return null;
                      }).then(function(room) {
                        if (room && room.room_id) {
                          console.log('[大致] 获取房间信息成功（已有房间ID）:', room);
                          window._dazhiCurrentRoomId = room.room_id;
                          window._dazhiCurrentRoomAgents = room.agents || [];
                          if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
                          console.log('[大致] 更新后的agents（已有房间ID）:', window._dazhiCurrentRoomAgents);
                          
                          // 如果房间有agents，清除手动关闭标记（因为房间存在且有agents，说明群聊应该可用）
                          if (room.agents && room.agents.length > 0) {
                            clearGroupChatManuallyClosed();
                            console.log('[大致] 已清除手动关闭标记（已有房间且有agents），下次刷新会自动恢复群聊');
                          }
                          
                          // 如果房间有agents，显示群聊tab
                          if (room.agents && room.agents.length > 0) {
                            console.log('[大致] 房间已有agents，显示群聊tab（已有房间ID）');
                            showGroupTab(); // 使用统一函数，会自动隐藏+号按钮
                            var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
                            if (groupTab) {
                              console.log('[大致] 群聊tab已显示（已有房间ID）');
                              // 如果当前是单聊模式，切换到群聊模式
                              var activeTab = document.querySelector('.dazhi-chat-tab.active');
                              var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
                              if (currentMode === 'single') {
                                console.log('[大致] 切换到群聊模式（已有房间）');
                                setTimeout(function() {
                                  groupTab.click();
                                  // 验证切换
                                  setTimeout(function() {
                                    var newActiveTab = document.querySelector('.dazhi-chat-tab.active');
                                    var newMode = newActiveTab ? newActiveTab.getAttribute('data-mode') : 'single';
                                    console.log('[大致] 切换后模式:', newMode);
                                  }, 100);
                                }, 50);
                              }
                            }
                            // 更新header成员显示
                            if (typeof updateHeaderMembers === 'function') updateHeaderMembers();
                          }
                        }
                        
                        // 调用加入接口
                        return fetch(window._apiOrigin() + '/api/dazhi/room/' + encodeURIComponent(window._dazhiCurrentRoomId) + '/join', {
                          method: 'POST',
                          headers: { 'Content-Type': 'application/json' },
                          body: JSON.stringify({ agent: agentToJoin })
                        });
                      }).then(function(r) {
                        if (r && r.ok) {
                          return r.json();
                        }
                        return null;
                      }).then(function(roomData) {
                        console.log('[大致] 加入接口返回（已有房间）:', roomData);
                        if (roomData && roomData.agents) {
                          window._dazhiCurrentRoomAgents = roomData.agents || [];
                        } else {
                          window._dazhiCurrentRoomAgents = (window._dazhiCurrentRoomAgents || []).concat([agentToJoin]);
                        }
                        
                        // 清除手动关闭标记（用户重新加入了智能体，下次刷新应该自动恢复）
                        clearGroupChatManuallyClosed();
                        console.log('[大致] 已清除手动关闭标记（已有房间），下次刷新会自动恢复群聊');
                        console.log('[大致] 最终agents（已有房间）:', window._dazhiCurrentRoomAgents);
                        // 显示群聊tab（如果还没显示）
                        showGroupTab(); // 使用统一函数，会自动隐藏+号按钮
                        var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
                        if (groupTab) {
                          console.log('[大致] 群聊tab已显示（已有房间）');
                          // 如果当前是单聊模式，切换到群聊模式
                          var activeTab = document.querySelector('.dazhi-chat-tab.active');
                          var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
                          if (currentMode === 'single') {
                            console.log('[大致] 切换到群聊模式（已有房间）');
                            setTimeout(function() {
                              groupTab.click();
                              // 验证切换
                              setTimeout(function() {
                                var newActiveTab = document.querySelector('.dazhi-chat-tab.active');
                                var newMode = newActiveTab ? newActiveTab.getAttribute('data-mode') : 'single';
                                console.log('[大致] 切换后模式:', newMode);
                              }, 100);
                            }, 50);
                          }
                        }
                        // 更新header成员显示
                        if (typeof updateHeaderMembers === 'function') {
                          console.log('[大致] 调用updateHeaderMembers（已有房间）');
                          updateHeaderMembers();
                        }
                        // 刷新房间列表
                        if (typeof fetchGroupRoomAndList === 'function') {
                          console.log('[大致] 调用fetchGroupRoomAndList（已有房间）');
                          fetchGroupRoomAndList();
                        }
                      }).catch(function(err) {
                        console.error('[大致] 加入智能体失败（已有房间）:', err);
                      });
                    }
                  }
                  // 延迟执行，确保tab切换完成
                  console.log('[大致] 设置延迟执行 doJoinAgent');
                  setTimeout(doJoinAgent, 100);
                }
              }
            }
          } catch (e) {}
        }
        var reader = r.body.getReader();
        var decoder = new TextDecoder();
        function read() {
          return reader.read().then(function(result) {
            if (result.done) {
              if (buf) buf.split('\n').forEach(processLine);
              return null;
            }
            buf += decoder.decode(result.value, { stream: true });
            var parts = buf.split('\n');
            buf = parts.pop();
            parts.forEach(processLine);
            return read();
          });
        }
        return read();
      }
      // 检查响应状态，如果不是200-299，先尝试读取错误信息
      if (!r.ok) {
        // 尝试读取错误响应（可能是JSON或文本）
        return r.text().then(function(text) {
          try {
            var errorData = JSON.parse(text);
            return errorData;
          } catch (e) {
            // 如果不是JSON，返回错误对象
            throw new Error('服务器错误: ' + r.status + ' ' + r.statusText + (text ? ': ' + text.substring(0, 100) : ''));
          }
        });
      }
      return r.json();
    }).then(function(data){
      if (data === null) return;
      // 检查是否有错误信息
      if (data.error || data.detail) {
        var errorMsg = data.error || data.detail || '服务器返回错误';
        console.error('[大致] 服务器错误:', errorMsg);
        addMsg('assistant', '俺这边暂时连不上，您稍后再试。');
        return;
      }
      if (data && typeof data.reply_text !== 'undefined') {
        // 保存消息时包含 from_agent 信息
        var list = loadMessagesFromStorage();
        list.push({ role: 'assistant', content: data.reply_text || '俺这边没接上，您再试下？', from_agent: data.from_agent, capability_notice: data.capability_notice || null, ts: Date.now() });
        saveMessagesToStorage(list);
        renderMergedMessages(list, []);
        if (data.navigate_route) {
          // V06-03: 禁止从创编页面自动跳转，避免打断创作流程
          var _curPath2 = (window.location && window.location.pathname) || '';
          if (_curPath2.indexOf('/creative/') !== 0 && _curPath2 !== data.navigate_route) {
            console.log('[大致] 即将跳转:', data.navigate_route);
            window.location.href = data.navigate_route;
          } else {
            console.log('[大致] 跳转已拦截（当前在创编页或已在目标页）:', _curPath2, '→', data.navigate_route);
          }
        }
        if (data.action === 'open_task_manager') {
          console.log('[大致] 打开任务管理窗口');
          openUnifiedTaskManagerWindow();
        }
        if (data.action === 'join_agent' && data.action_params && data.action_params.agent) {
          var agentToJoin = data.action_params.agent; // 定义 agentToJoin 变量
          console.log('[大致] 加入智能体到群聊:', agentToJoin);
          // 如果当前是单聊模式，先切换到群聊模式
          var activeTab = document.querySelector('.dazhi-chat-tab.active');
          var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
          if (currentMode === 'single') {
            // 显示群聊tab并切换到群聊模式
            var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
            if (groupTab) {
              groupTab.style.display = 'flex';
              setTimeout(function() {
                groupTab.click();
              }, 50);
            }
          }
          // 获取或创建当前房间
          function doJoinAgent() {
            if (!window._dazhiCurrentRoomId) {
              // 先获取或创建房间（GET接口会自动创建）
              fetch(window._apiOrigin() + '/api/dazhi/room/current').then(function(r) {
                if (r.ok) {
                  return r.json();
                }
                return null;
              }).then(function(room) {
                if (room && room.room_id) {
                  window._dazhiCurrentRoomId = room.room_id;
                  window._dazhiCurrentRoomAgents = room.agents || [];
                  if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
                  // 显示群聊tab（如果还没显示）
                  var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
                  if (groupTab) {
                    groupTab.style.display = 'flex';
                    // 如果当前是单聊模式，切换到群聊模式
                    var activeTab = document.querySelector('.dazhi-chat-tab.active');
                    var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
                    if (currentMode === 'single') {
                      setTimeout(function() {
                        groupTab.click();
                      }, 50);
                    }
                  }
                  // 调用加入接口
                  fetch(window._apiOrigin() + '/api/dazhi/room/' + encodeURIComponent(window._dazhiCurrentRoomId) + '/join', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ agent: agentToJoin })
                  }).then(function(r2) {
                    if (r2.ok) {
                      return r2.json();
                    }
                    return null;
                  }).then(function(roomData) {
                    if (roomData && roomData.agents) {
                      window._dazhiCurrentRoomAgents = roomData.agents || [];
                    } else {
                      window._dazhiCurrentRoomAgents = (window._dazhiCurrentRoomAgents || []).concat([agentToJoin]);
                    }
                    
                    // 清除手动关闭标记（用户重新加入了智能体，下次刷新应该自动恢复）
                    clearGroupChatManuallyClosed();
                    console.log('[大致] 已清除手动关闭标记（非流式），下次刷新会自动恢复群聊');
                    
                    // 显示群聊tab（如果还没显示）
                    var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
                    if (groupTab) {
                      groupTab.style.display = 'flex';
                      // 如果当前是单聊模式，切换到群聊模式
                      var activeTab = document.querySelector('.dazhi-chat-tab.active');
                      var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
                      if (currentMode === 'single') {
                        setTimeout(function() {
                          groupTab.click();
                        }, 50);
                      }
                    }
                    // 更新header成员显示
                    if (typeof updateHeaderMembers === 'function') updateHeaderMembers();
                    // 刷新房间列表
                    if (typeof fetchGroupRoomAndList === 'function') fetchGroupRoomAndList();
                  }).catch(function(err) {
                    console.error('[大致] 加入智能体失败:', err);
                  });
                }
              }).catch(function(err) {
                console.error('[大致] 获取房间失败:', err);
              });
            } else {
              // 已有房间ID，直接调用加入接口
              fetch(window._apiOrigin() + '/api/dazhi/room/' + encodeURIComponent(window._dazhiCurrentRoomId) + '/join', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ agent: agentToJoin })
              }).then(function(r) {
                if (r.ok) {
                  return r.json();
                }
                return null;
              }).then(function(roomData) {
                if (roomData && roomData.agents) {
                  window._dazhiCurrentRoomAgents = roomData.agents || [];
                } else {
                  window._dazhiCurrentRoomAgents = (window._dazhiCurrentRoomAgents || []).concat([agentToJoin]);
                }
                
                // 清除手动关闭标记（用户重新加入了智能体，下次刷新应该自动恢复）
                clearGroupChatManuallyClosed();
                console.log('[大致] 已清除手动关闭标记（已有房间ID直接加入），下次刷新会自动恢复群聊');
                
                updateHeaderMembers();
                if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
                // 刷新房间列表
                if (typeof fetchGroupRoomAndList === 'function') fetchGroupRoomAndList();
              }).catch(function(err) {
                console.error('[大致] 加入智能体失败:', err);
              });
            }
          }
          // 延迟执行，确保tab切换完成
          setTimeout(doJoinAgent, 100);
        }
      }
    }).catch(function(err){
      console.warn('[大致] 请求失败', err);
      addMsg('assistant', '俺这边暂时连不上，您稍后再试。');
    }).finally(function(){ sendBtn.disabled = false; });
    }
    
    // 直接调用 doSend，不再需要旧的 targetAgent 逻辑（已改用 target_agents）
    doSend();
  }

