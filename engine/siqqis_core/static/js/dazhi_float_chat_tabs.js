// dazhi_float_chat_tabs.js — 群聊 tab / 房间 / 权限
  (function initChatTabs() {
    var tabs = document.getElementById('dazhi-chat-tabs');
    var targetRow = document.getElementById('dazhi-target-row');
    var permHint = document.getElementById('dazhi-permissions-hint');
    if (!tabs || !targetRow) return;
    function setPermissionsHint() {
      if (!permHint) return;
      fetch(window._apiOrigin() + '/api/dazhi/agents/permissions').then(function(r) { return r.json(); }).then(function(p) {
        var canExec = [];
        if (p.dazhi) canExec.push('大致');
        if (p.director) canExec.push('导演');
        if (p.dispatch) canExec.push('塔台');
        if (p.plumber) canExec.push('管道工');
        var onlyChat = [];
        if (!p.director) onlyChat.push('导演');
        if (!p.dispatch) onlyChat.push('塔台');
        if (!p.plumber) onlyChat.push('管道工');
        if (canExec.length >= 4) permHint.textContent = '您可对全部智能体下发执行。';
        else if (onlyChat.length > 0) permHint.textContent = '您可对' + (canExec.length ? canExec.join('、') + '下发执行' : '大致聊天') + '；' + onlyChat.join('、') + '仅聊天。';
        else permHint.textContent = '您可对' + canExec.join('、') + '下发执行。';
        permHint.style.display = 'block';
      }).catch(function() { permHint.style.display = 'none'; });
    }
    tabs.querySelectorAll('.dazhi-chat-tab').forEach(function(tab) {
      // 确保tab可点击
      tab.style.pointerEvents = 'auto';
      tab.style.zIndex = '11';
      
      tab.addEventListener('click', function(e) {
        e.preventDefault();
        e.stopPropagation();
        console.log('[大致] Tab点击事件触发, mode:', this.getAttribute('data-mode'), 'target:', e.target);
        
        // 如果点击的是关闭按钮，不切换tab
        if (e.target.classList.contains('dazhi-tab-close')) {
          console.log('[大致] 点击的是关闭按钮，不切换tab');
          return;
        }
        
        tabs.querySelectorAll('.dazhi-chat-tab').forEach(function(t) { t.classList.remove('active'); });
        this.classList.add('active');
        var mode = this.getAttribute('data-mode');
        console.log('[大致] Tab切换成功, mode:', mode);
        // 设置panel的data属性，用于CSS区分颜色
        if (panel) panel.setAttribute('data-chat-mode', mode);
        // 群聊模式下显示"发给："下拉框
        if (targetRow) {
          if (mode === 'group') {
            targetRow.style.display = 'flex';
            // 动态更新下拉框选项（根据当前房间中的智能体）
            updateTargetAgentSelect();
          } else {
            targetRow.style.display = 'none';
            toUserIds = [];
            toUsernames = [];
            updateToUsersDisplay();
            hideSuggestions();
          }
        }
        if (permHint) permHint.style.display = mode === 'group' ? 'block' : 'none';
        // 显示/隐藏header菜单按钮和成员
        var menuBtn = document.getElementById('dazhi-panel-menu-btn');
        var membersEl = document.getElementById('dazhi-header-members');
        if (menuBtn) menuBtn.style.display = mode === 'group' ? 'block' : 'none';
        if (membersEl) membersEl.style.display = mode === 'group' ? 'flex' : 'none';
        
        // 确保群聊tab的文本内容正确（在切换tab时检查）
        if (mode === 'group') {
          var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
          if (groupTab) {
            var labelEl = groupTab.querySelector('.dazhi-group-tab-label');
            if (labelEl && labelEl.textContent !== 'Onetake VACE 指挥部') {
              console.warn('[大致] Tab切换时发现群聊tab标签文本异常，恢复为"Onetake VACE 指挥部"', labelEl.textContent);
              labelEl.textContent = 'Onetake VACE 指挥部';
            }
            // 检查tab的textContent是否包含成员名字
            var tabText = groupTab.textContent || '';
            if (tabText.includes('导演') || tabText.includes('塔台') || tabText.includes('管道工') || (tabText.includes('大致') && tabText !== '大致')) {
              console.error('[大致] Tab切换时发现群聊tab文本内容异常，正在清理', tabText);
              groupTab.innerHTML = '<span class="dazhi-group-tab-label">Onetake VACE 指挥部</span><span class="dazhi-tab-close" title="关闭群聊">×</span>';
            }
            // 确保tab容器中没有成员标签
            var memberTagsInTab = groupTab.querySelectorAll('.dazhi-member-tag');
            if (memberTagsInTab.length > 0) {
              console.error('[大致] Tab切换时发现群聊tab中有成员标签，正在移除', memberTagsInTab.length);
              memberTagsInTab.forEach(function(tag) {
                tag.remove();
              });
            }
          }
        }
        
        // 切换 tab 时重新加载对应的消息
        messagesEl.innerHTML = '';
        var chatList = loadMessagesFromStorage();
        renderMergedMessages(chatList, []);
        if (mode === 'group') {
          setPermissionsHint();
          // 如果当前没有房间ID，尝试获取或创建
          if (!window._dazhiCurrentRoomId) {
            fetchGroupRoomAndList();
          }
        } else {
          // 单聊模式下隐藏成员和菜单
          if (membersEl) membersEl.innerHTML = '';
          if (menuBtn) menuBtn.style.display = 'none';
        }
      });
    });
    // 显示/隐藏群聊tab的函数（全局函数，供流式响应使用）
    window.showGroupTab = function() {
      var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
      var addBtn = document.getElementById('dazhi-tab-add');
      console.log('[大致] showGroupTab 调用, groupTab存在:', !!groupTab, 'addBtn存在:', !!addBtn);
      if (groupTab) {
        // 确保群聊tab的文本内容正确（只显示"Onetake VACE 指挥部"）
        var labelEl = groupTab.querySelector('.dazhi-group-tab-label');
        if (labelEl) {
          // 如果标签文本被修改了，恢复为"Onetake VACE 指挥部"
          if (labelEl.textContent !== 'Onetake VACE 指挥部') {
            console.warn('[大致] 群聊tab标签文本异常，恢复为"Onetake VACE 指挥部"', labelEl.textContent);
            labelEl.textContent = 'Onetake VACE 指挥部';
          }
        }
        // 确保tab容器中没有成员标签
        var memberTagsInTab = groupTab.querySelectorAll('.dazhi-member-tag');
        if (memberTagsInTab.length > 0) {
          console.error('[大致] 警告：群聊tab中发现成员标签，正在移除', memberTagsInTab.length);
          memberTagsInTab.forEach(function(tag) {
            tag.remove();
          });
        }
        // 确保tab的textContent只包含"Onetake VACE 指挥部"和关闭按钮
        var tabText = groupTab.textContent || '';
        if (tabText.includes('导演') || tabText.includes('塔台') || tabText.includes('管道工')) {
          console.error('[大致] 警告：群聊tab文本内容异常，正在清理', tabText);
          // 清理tab内容，只保留label和关闭按钮
          groupTab.innerHTML = '<span class="dazhi-group-tab-label">Onetake VACE 指挥部</span><span class="dazhi-tab-close" title="关闭群聊">×</span>';
        }
        groupTab.style.display = 'flex';
        console.log('[大致] 群聊tab display设置为flex');
        // 隐藏+号按钮
        if (addBtn) {
          addBtn.style.display = 'none';
          console.log('[大致] +号按钮已隐藏');
        } else {
          console.warn('[大致] +号按钮元素未找到，无法隐藏');
        }
        console.log('[大致] 群聊tab已显示');
      } else {
        console.error('[大致] 群聊tab元素未找到');
      }
    };
    window.hideGroupTab = function() {
      var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
      var addBtn = document.getElementById('dazhi-tab-add');
      if (groupTab) {
        groupTab.style.display = 'none';
        // 显示+号按钮
        if (addBtn) addBtn.style.display = 'flex';
        // 如果当前是群聊tab，切换到单聊tab
        if (groupTab.classList.contains('active')) {
          var singleTab = document.querySelector('.dazhi-chat-tab[data-mode="single"]');
          if (singleTab) singleTab.click();
        }
      }
    };
    
    // 为了向后兼容，也在局部作用域定义（供initChatTabs内部使用）
    function showGroupTab() {
      return window.showGroupTab();
    }
    function hideGroupTab() {
      return window.hideGroupTab();
    }
    
    // 检查用户是否手动关闭了群聊（全局函数，供流式响应使用）
    window.isGroupChatManuallyClosed = function() {
      try {
        return sessionStorage.getItem('dazhi_group_chat_manually_closed') === 'true';
      } catch (e) {
        return false;
      }
    };
    
    // 标记用户手动关闭了群聊（全局函数）
    window.markGroupChatManuallyClosed = function() {
      try {
        sessionStorage.setItem('dazhi_group_chat_manually_closed', 'true');
      } catch (e) {
        console.error('[大致] 保存手动关闭标记失败:', e);
      }
    };
    
    // 清除手动关闭标记（当用户重新加入群聊时）（全局函数，供流式响应使用）
    window.clearGroupChatManuallyClosed = function() {
      try {
        sessionStorage.removeItem('dazhi_group_chat_manually_closed');
      } catch (e) {
        console.error('[大致] 清除手动关闭标记失败:', e);
      }
    };
    
    // 为了向后兼容，也在局部作用域定义（供initChatTabs内部使用）
    function isGroupChatManuallyClosed() {
      return window.isGroupChatManuallyClosed();
    }
    function markGroupChatManuallyClosed() {
      return window.markGroupChatManuallyClosed();
    }
    function clearGroupChatManuallyClosed() {
      return window.clearGroupChatManuallyClosed();
    }
    
    // 检查并恢复群聊状态（在initChatTabs作用域内定义，供初始化调用）
    function checkAndRestoreGroupChat() {
      console.log('[大致] 检查群聊状态（页面初始化）');
      
      // 如果用户手动关闭了群聊，不自动恢复
      if (window.isGroupChatManuallyClosed && window.isGroupChatManuallyClosed()) {
        console.log('[大致] 用户手动关闭了群聊，不自动恢复');
        return;
      }
      
      fetch(window._apiOrigin() + '/api/dazhi/room/current').then(function(r) {
        if (!r.ok) {
          console.log('[大致] 获取房间失败，可能未登录');
          return null;
        }
        return r.json();
      }).then(function(room) {
        if (room && room.room_id) {
          console.log('[大致] 发现已存在的群聊房间: room_id=%s, agents=%s', room.room_id, room.agents);
          window._dazhiCurrentRoomId = room.room_id;
          window._dazhiCurrentRoomAgents = room.agents || [];
          if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
          // 如果房间有agents，显示群聊tab并自动切换到群聊模式
          if (room.agents && room.agents.length > 0) {
            console.log('[大致] 恢复群聊tab显示（页面初始化）');
            showGroupTab(); // 使用统一的显示函数，会自动隐藏+号按钮
            var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
            if (groupTab) {
              // 自动切换到群聊模式（如果当前不是群聊模式）
              var activeTab = document.querySelector('.dazhi-chat-tab.active');
              var currentMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
              if (currentMode !== 'group') {
                console.log('[大致] 自动切换到群聊模式（恢复群聊状态）');
                // 延迟一点执行，确保DOM已更新
                setTimeout(function() {
                  groupTab.click();
                  // 验证切换是否成功
                  setTimeout(function() {
                    var newActiveTab = document.querySelector('.dazhi-chat-tab.active');
                    var newMode = newActiveTab ? newActiveTab.getAttribute('data-mode') : 'single';
                    console.log('[大致] 切换后模式:', newMode);
                    if (newMode !== 'group') {
                      console.warn('[大致] 自动切换失败，强制切换');
                      // 强制切换
                      document.querySelectorAll('.dazhi-chat-tab').forEach(function(t) { t.classList.remove('active'); });
                      groupTab.classList.add('active');
                      if (panel) panel.setAttribute('data-chat-mode', 'group');
                      // 触发切换逻辑
                      var targetRow = document.getElementById('dazhi-target-row');
                      var permHint = document.getElementById('dazhi-permissions-hint');
                      if (targetRow) targetRow.style.display = 'none';
                      if (permHint) permHint.style.display = 'block';
                      var menuBtn = document.getElementById('dazhi-panel-menu-btn');
                      var membersEl = document.getElementById('dazhi-header-members');
                      if (menuBtn) menuBtn.style.display = 'block';
                      if (membersEl) membersEl.style.display = 'flex';
                      // 重新加载消息
                      messagesEl.innerHTML = '';
                      var chatList = loadMessagesFromStorage();
                      renderMergedMessages(chatList, []);
                      if (typeof setPermissionsHint === 'function') setPermissionsHint();
                      if (typeof updateHeaderMembers === 'function') updateHeaderMembers();
                    }
                  }, 100);
                }, 50);
              } else {
                // 如果已经是群聊模式，直接更新成员显示
                if (typeof updateHeaderMembers === 'function') updateHeaderMembers();
              }
            }
          } else {
            console.log('[大致] 房间没有agents，隐藏群聊tab（页面初始化）');
            hideGroupTab();
          }
        } else {
          console.log('[大致] 没有已存在的群聊房间（页面初始化）');
          hideGroupTab();
        }
      }).catch(function(err) {
        console.error('[大致] 检查群聊状态失败（页面初始化）:', err);
      });
    }
    // +号按钮点击事件：打开群聊
    var addBtn = document.getElementById('dazhi-tab-add');
    if (addBtn) {
      console.log('[大致] +号按钮元素找到，绑定点击事件');
      addBtn.addEventListener('click', function(e) {
        e.preventDefault();
        e.stopPropagation();
        console.log('[大致] +号按钮被点击，准备打开群聊');
        
        // 先检查是否有已存在的群聊房间
        fetch(window._apiOrigin() + '/api/dazhi/room/current', { credentials: 'same-origin' })
          .then(function(r) {
            console.log('[大致] 获取房间API响应状态:', r.status);
            if (r.status === 401) {
              console.log('[大致] 未登录，无法打开群聊');
              return null;
            }
            if (!r.ok) {
              console.log('[大致] 获取房间API失败，状态码:', r.status);
              return null;
            }
            return r.json();
          })
          .then(function(room) {
            console.log('[大致] 获取房间结果:', room);
            if (room && room.room_id && room.agents && room.agents.length > 0) {
              // 有已存在的群聊房间，恢复群聊状态
              console.log('[大致] 发现已存在的群聊房间，恢复群聊状态');
              window._dazhiCurrentRoomId = room.room_id;
              window._dazhiCurrentRoomAgents = room.agents || [];
              if (window.clearGroupChatManuallyClosed) window.clearGroupChatManuallyClosed();
              console.log('[大致] 调用showGroupTab()');
              if (typeof showGroupTab === 'function') showGroupTab();
              // 切换到群聊模式
              var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
              console.log('[大致] 群聊tab元素:', groupTab);
              if (groupTab) {
                console.log('[大致] 点击群聊tab');
                groupTab.click();
              } else {
                console.error('[大致] 群聊tab元素未找到');
              }
              // 更新成员显示（延迟执行，确保tab切换完成）
              setTimeout(function() {
                if (typeof updateHeaderMembers === 'function') {
                  updateHeaderMembers();
                }
                if (typeof fetchGroupRoomAndList === 'function') {
                  fetchGroupRoomAndList();
                }
              }, 50);
            } else {
              // 没有群聊房间，创建新房间（通过切换到群聊模式触发）
              console.log('[大致] 没有已存在的群聊房间，创建新群聊');
              if (window.clearGroupChatManuallyClosed) window.clearGroupChatManuallyClosed();
              console.log('[大致] 调用showGroupTab()');
              if (typeof showGroupTab === 'function') showGroupTab();
              // 切换到群聊模式（会自动创建房间）
              var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
              console.log('[大致] 群聊tab元素:', groupTab);
              if (groupTab) {
                console.log('[大致] 点击群聊tab');
                groupTab.click();
                // 群聊模式切换时会自动调用 fetchGroupRoomAndList 创建房间
              } else {
                console.error('[大致] 群聊tab元素未找到');
              }
            }
          })
          .catch(function(err) {
            console.error('[大致] 打开群聊失败:', err);
            // 即使失败，也尝试显示群聊tab
            if (window.clearGroupChatManuallyClosed) window.clearGroupChatManuallyClosed();
            console.log('[大致] 错误处理：调用showGroupTab()');
            if (window.showGroupTab) window.showGroupTab();
            var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
            if (groupTab) {
              console.log('[大致] 错误处理：点击群聊tab');
              groupTab.click();
            }
          });
      });
    } else {
      console.error('[大致] +号按钮元素未找到！');
    }
    
    // 关闭群聊tab的事件处理（点击X按钮）
    var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
    if (groupTab) {
      var closeBtn = groupTab.querySelector('.dazhi-tab-close');
      if (closeBtn) {
        closeBtn.addEventListener('click', function(e) {
          e.stopPropagation(); // 阻止触发tab切换事件
          console.log('[大致] 用户手动关闭群聊tab');
          
          // 确认用户真的要关闭群聊
          if (window.dazhiConfirm) {
            window.dazhiConfirm('确定要关闭群聊吗？关闭后刷新页面不会自动恢复，需要重新加入智能体才能使用群聊功能.').then(function(result) {
              if (!result) return;
              
              // 标记用户手动关闭了群聊（这样刷新后不会自动恢复）
              if (window.markGroupChatManuallyClosed) window.markGroupChatManuallyClosed();
              
              // 隐藏群聊tab，但不清空聊天记录
              if (typeof hideGroupTab === 'function') hideGroupTab();
              // 清空当前房间ID和成员列表（UI状态），但保留sessionStorage中的消息
              window._dazhiCurrentRoomId = null;
              window._dazhiCurrentRoomAgents = [];
              if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
            });
          } else {
            // 降级到原生confirm
            if (!confirm('确定要关闭群聊吗？关闭后刷新页面不会自动恢复，需要重新加入智能体才能使用群聊功能。')) {
              return;
            }
            
            // 标记用户手动关闭了群聊（这样刷新后不会自动恢复）
            if (window.markGroupChatManuallyClosed) window.markGroupChatManuallyClosed();
            
            // 隐藏群聊tab，但不清空聊天记录
            if (typeof hideGroupTab === 'function') hideGroupTab();
            // 清空当前房间ID和成员列表（UI状态），但保留sessionStorage中的消息
            window._dazhiCurrentRoomId = null;
            window._dazhiCurrentRoomAgents = [];
            if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
          }
          return;
          
          // 标记用户手动关闭了群聊（这样刷新后不会自动恢复）
          if (window.markGroupChatManuallyClosed) window.markGroupChatManuallyClosed();
          
          // 隐藏群聊tab，但不清空聊天记录
          if (typeof hideGroupTab === 'function') hideGroupTab();
          // 清空当前房间ID和成员列表（UI状态），但保留sessionStorage中的消息
          window._dazhiCurrentRoomId = null;
          window._dazhiCurrentRoomAgents = [];
          // 清空消息显示区域（下次打开时是空的）
          messagesEl.innerHTML = '';
          // 隐藏群聊相关的UI元素
          var menuBtn = document.getElementById('dazhi-panel-menu-btn');
          var membersEl = document.getElementById('dazhi-header-members');
          if (menuBtn) menuBtn.style.display = 'none';
          if (membersEl) {
            membersEl.innerHTML = '';
            membersEl.style.display = 'none';
          }
          if (permHint) permHint.style.display = 'none';
          
          console.log('[大致] 群聊tab已关闭，但聊天记录已保留。刷新页面不会自动恢复。');
        });
      }
    }
    // 初始化时设置默认模式
    if (panel) {
      var activeTab = document.querySelector('.dazhi-chat-tab.active');
      var defaultMode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
      panel.setAttribute('data-chat-mode', defaultMode);
      
      // 初始化+号按钮的显示状态（如果群聊tab已显示，隐藏+号；否则显示+号）
      var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
      var addBtn = document.getElementById('dazhi-tab-add');
      if (addBtn) {
        if (groupTab && groupTab.style.display !== 'none') {
          addBtn.style.display = 'none';
        } else {
          addBtn.style.display = 'flex';
        }
      }
      
      // 初始化时检查是否有活跃的群聊房间（页面加载时立即检查）
      console.log('[大致] 页面初始化，检查群聊状态');
      
      // 添加 MutationObserver 监控群聊tab的变化，防止被错误修改
      var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
      if (groupTab) {
        var observer = new MutationObserver(function(mutations) {
          mutations.forEach(function(mutation) {
            if (mutation.type === 'childList' || mutation.type === 'characterData' || mutation.type === 'attributes') {
              var labelEl = groupTab.querySelector('.dazhi-group-tab-label');
              if (labelEl && labelEl.textContent !== 'Onetake VACE 指挥部') {
                console.error('[大致] MutationObserver: 检测到群聊tab标签文本被修改，恢复为"Onetake VACE 指挥部"', labelEl.textContent);
                labelEl.textContent = 'Onetake VACE 指挥部';
              }
              var tabText = groupTab.textContent || '';
              if (tabText.includes('导演') || tabText.includes('塔台') || tabText.includes('管道工') || (tabText.includes('大致') && tabText !== '大致')) {
                console.error('[大致] MutationObserver: 检测到群聊tab文本内容异常，正在清理', tabText);
                groupTab.innerHTML = '<span class="dazhi-group-tab-label">Onetake VACE 指挥部</span><span class="dazhi-tab-close" title="关闭群聊">×</span>';
              }
              // 检查是否有成员标签被添加到tab中
              var memberTagsInTab = groupTab.querySelectorAll('.dazhi-member-tag');
              if (memberTagsInTab.length > 0) {
                console.error('[大致] MutationObserver: 检测到群聊tab中有成员标签，正在移除', memberTagsInTab.length);
                memberTagsInTab.forEach(function(tag) {
                  tag.remove();
                });
              }
            }
          });
        });
        observer.observe(groupTab, {
          childList: true,
          subtree: true,
          characterData: true,
          attributes: false
        });
        console.log('[大致] MutationObserver 已启动，监控群聊tab变化');
      }
      
      // 延迟一点执行，确保所有函数都已定义
      setTimeout(function() {
        checkAndRestoreGroupChat();
      }, 100);
    }
    // 更新"发给："下拉框选项（根据当前房间中的智能体）
    function updateTargetAgentSelect() {
      var targetSelect = document.getElementById('dazhi-target-agent');
      if (!targetSelect) return;
      
      var agents = (window._dazhiCurrentRoomAgents || []);
      var agentNames = {
        'dazhi': '大致',
        'director': '导演',
        'dispatch': '塔台',
        'plumber': '管道工'
      };
      
      // 清空现有选项（保留"全部（自动）"）
      var autoOption = targetSelect.querySelector('option[value="auto"]');
      targetSelect.innerHTML = '';
      if (autoOption) {
        targetSelect.appendChild(autoOption);
      } else {
        var opt = document.createElement('option');
        opt.value = 'auto';
        opt.textContent = '全部（自动）';
        targetSelect.appendChild(opt);
      }
      
      // 添加当前房间中的智能体选项
      agents.forEach(function(agentId) {
        if (agentNames[agentId]) {
          var opt = document.createElement('option');
          opt.value = agentId;
          opt.textContent = agentNames[agentId];
          targetSelect.appendChild(opt);
        }
      });
      
      // 如果当前房间中没有智能体，至少添加"大致"
      if (agents.length === 0) {
        var opt = document.createElement('option');
        opt.value = 'dazhi';
        opt.textContent = '大致';
        targetSelect.appendChild(opt);
      }
      
      // 默认选择"全部（自动）"
      targetSelect.value = 'auto';
    }

    function updateHeaderMembers() {
      var membersEl = document.getElementById('dazhi-header-members');
      if (!membersEl) {
        console.error('[大致] updateHeaderMembers: dazhi-header-members 元素未找到');
        return;
      }
      
      // 在更新成员之前，先确保群聊tab的文本内容正确
      var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
      if (groupTab) {
        var labelEl = groupTab.querySelector('.dazhi-group-tab-label');
        if (labelEl && labelEl.textContent !== 'Onetake VACE 指挥部') {
          console.warn('[大致] updateHeaderMembers: 发现群聊tab标签文本异常，恢复为"Onetake VACE 指挥部"', labelEl.textContent);
          labelEl.textContent = 'Onetake VACE 指挥部';
        }
        // 检查tab的textContent是否包含成员名字
        var tabText = groupTab.textContent || '';
        if (tabText.includes('导演') || tabText.includes('塔台') || tabText.includes('管道工') || (tabText.includes('大致') && tabText !== '大致')) {
          console.error('[大致] updateHeaderMembers: 发现群聊tab文本内容异常，正在清理', tabText);
          groupTab.innerHTML = '<span class="dazhi-group-tab-label">Onetake VACE 指挥部</span><span class="dazhi-tab-close" title="关闭群聊">×</span>';
        }
        // 确保tab容器中没有成员标签
        var memberTagsInTab = groupTab.querySelectorAll('.dazhi-member-tag');
        if (memberTagsInTab.length > 0) {
          console.error('[大致] updateHeaderMembers: 发现群聊tab中有成员标签，正在移除', memberTagsInTab.length);
          memberTagsInTab.forEach(function(tag) {
            tag.remove();
          });
        }
      }
      
      // 确保成员标签只添加到正确的容器中，不会出现在tab旁边
      // 检查成员元素是否在正确的位置（应该在 dazhi-panel-header-right 中）
      var parentEl = membersEl.parentElement;
      if (!parentEl || !parentEl.classList.contains('dazhi-panel-header-right')) {
        console.error('[大致] 警告：dazhi-header-members 不在正确的位置！', parentEl);
        // 如果不在正确位置，尝试移动到正确位置
        var headerRight = document.querySelector('.dazhi-panel-header-right');
        if (headerRight) {
          headerRight.insertBefore(membersEl, headerRight.firstChild);
        }
      }
      
      var names = { dazhi: '大致', director: '导演', dispatch: '塔台', plumber: '管道工' };
      var agents = (window._dazhiCurrentRoomAgents || []);
      var allMembers = ['大致'].concat(agents);
      membersEl.innerHTML = '';
      allMembers.forEach(function(agent) {
        var tag = document.createElement('span');
        tag.className = 'dazhi-member-tag';
        tag.textContent = names[agent] || agent;
        membersEl.appendChild(tag);
      });
      
      // 更新完成后，再次检查群聊tab的文本内容
      if (groupTab) {
        var labelElAfter = groupTab.querySelector('.dazhi-group-tab-label');
        if (labelElAfter && labelElAfter.textContent !== 'Onetake VACE 指挥部') {
          console.error('[大致] updateHeaderMembers: 更新后群聊tab标签文本异常，恢复为"Onetake VACE 指挥部"', labelElAfter.textContent);
          labelElAfter.textContent = 'Onetake VACE 指挥部';
        }
        var tabTextAfter = groupTab.textContent || '';
        if (tabTextAfter.includes('导演') || tabTextAfter.includes('塔台') || tabTextAfter.includes('管道工') || (tabTextAfter.includes('大致') && tabTextAfter !== '大致')) {
          console.error('[大致] updateHeaderMembers: 更新后群聊tab文本内容异常，正在清理', tabTextAfter);
          groupTab.innerHTML = '<span class="dazhi-group-tab-label">Onetake VACE 指挥部</span><span class="dazhi-tab-close" title="关闭群聊">×</span>';
        }
      }
      // 确保成员标签不会出现在tab容器中
      var tabsEl = document.getElementById('dazhi-chat-tabs');
      if (tabsEl) {
        var memberTagsInTabs = tabsEl.querySelectorAll('.dazhi-member-tag');
        if (memberTagsInTabs.length > 0) {
          console.error('[大致] 警告：发现成员标签错误地出现在tab容器中，正在移除', memberTagsInTabs.length);
          memberTagsInTabs.forEach(function(tag) {
            tag.remove();
          });
        }
        // 检查群聊tab的文本内容是否异常
        var groupTab = tabsEl.querySelector('.dazhi-chat-tab[data-mode="group"]');
        if (groupTab) {
          var labelEl = groupTab.querySelector('.dazhi-group-tab-label');
          if (labelEl && labelEl.textContent !== 'Onetake VACE 指挥部') {
            console.error('[大致] 警告：群聊tab标签文本异常，恢复为"Onetake VACE 指挥部"', labelEl.textContent);
            labelEl.textContent = 'Onetake VACE 指挥部';
          }
          // 检查tab的textContent是否包含成员名字
          var tabText = groupTab.textContent || '';
          if (tabText.includes('导演') || tabText.includes('塔台') || tabText.includes('管道工') || tabText.includes('大致') && tabText !== '大致') {
            console.error('[大致] 警告：群聊tab文本内容异常，正在清理', tabText);
            // 清理tab内容，只保留label和关闭按钮
            groupTab.innerHTML = '<span class="dazhi-group-tab-label">Onetake VACE 指挥部</span><span class="dazhi-tab-close" title="关闭群聊">×</span>';
          }
        }
      }
    }
    function fetchGroupRoomAndList() {
      var roomSelectMenu = document.getElementById('dazhi-room-select-menu');
      fetch(window._apiOrigin() + '/api/dazhi/room/current').then(function(r) {
        if (!r.ok) return null;
        return r.json();
      }).then(function(room) {
        if (room && room.room_id) {
          window._dazhiCurrentRoomId = room.room_id;
          window._dazhiCurrentRoomAgents = room.agents || [];
          if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
          console.log('[大致] fetchGroupRoomAndList 获取房间: room_id=%s, agents=%s', room.room_id, room.agents);
          // 如果有房间且有成员，显示群聊tab
          if (room.agents && room.agents.length > 0) {
            console.log('[大致] fetchGroupRoomAndList 显示群聊tab');
            var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
            if (groupTab) {
              groupTab.style.display = 'flex';
            }
          } else {
            console.log('[大致] fetchGroupRoomAndList 房间没有agents，隐藏群聊tab');
            hideGroupTab();
          }
          // 延迟更新成员显示，确保tab切换完成
          setTimeout(function() {
            // 在更新成员之前，再次确保群聊tab的文本内容正确
            var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
            if (groupTab) {
              var labelEl = groupTab.querySelector('.dazhi-group-tab-label');
              if (labelEl && labelEl.textContent !== 'Onetake VACE 指挥部') {
                console.warn('[大致] fetchGroupRoomAndList: 发现群聊tab标签文本异常，恢复为"Onetake VACE 指挥部"', labelEl.textContent);
                labelEl.textContent = 'Onetake VACE 指挥部';
              }
              var tabText = groupTab.textContent || '';
              if (tabText.includes('导演') || tabText.includes('塔台') || tabText.includes('管道工') || (tabText.includes('大致') && tabText !== '大致')) {
                console.error('[大致] fetchGroupRoomAndList: 发现群聊tab文本内容异常，正在清理', tabText);
                groupTab.innerHTML = '<span class="dazhi-group-tab-label">Onetake VACE 指挥部</span><span class="dazhi-tab-close" title="关闭群聊">×</span>';
              }
            }
            updateHeaderMembers();
          }, 50);
          fetch(window._apiOrigin() + '/api/dazhi/rooms').then(function(r2) { return r2.ok ? r2.json() : { rooms: [] }; }).then(function(data) {
            var rooms = (data && data.rooms) ? data.rooms : [];
            window._dazhiRoomsCache = rooms;
            if (roomSelectMenu) {
              roomSelectMenu.innerHTML = '';
              rooms.forEach(function(r) {
                var opt = document.createElement('option');
                opt.value = r.room_id;
                opt.textContent = '群聊 ' + (r.room_id ? r.room_id.substring(0, 8) : '') + (r.agents && r.agents.length ? ' (' + r.agents.join('、') + ')' : '');
                if (r.room_id === window._dazhiCurrentRoomId) opt.selected = true;
                roomSelectMenu.appendChild(opt);
              });
              if (!rooms.length) roomSelectMenu.innerHTML = '<option value="">暂无群聊</option>';
            }
          });
        }
      }).catch(function() {});
      // 退出群聊按钮
      var leaveItem = document.getElementById('dazhi-menu-leave-room');
      if (leaveItem && !leaveItem._bound) {
        leaveItem._bound = true;
        leaveItem.addEventListener('click', function() {
          var rid = window._dazhiCurrentRoomId;
          if (!rid) return;
          fetch(window._apiOrigin() + '/api/dazhi/room/' + encodeURIComponent(rid) + '/leave', { method: 'POST' }).then(function() {
            window._dazhiCurrentRoomId = null;
            window._dazhiCurrentRoomAgents = [];
            updateHeaderMembers();
            if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
            fetchGroupRoomAndList();
          });
          var menu = document.getElementById('dazhi-panel-menu');
          if (menu) menu.style.display = 'none';
        });
      }
      // 切换群聊下拉
      if (roomSelectMenu && !roomSelectMenu._bound) {
        roomSelectMenu._bound = true;
        roomSelectMenu.addEventListener('change', function() {
          var v = this.value;
          if (!v) return;
          window._dazhiCurrentRoomId = v;
          var rooms = (window._dazhiRoomsCache || []).filter(function(r) { return r.room_id === v; });
          if (rooms.length) {
            window._dazhiCurrentRoomAgents = rooms[0].agents || [];
            updateHeaderMembers();
            if (typeof updateTargetAgentSelect === 'function') updateTargetAgentSelect();
            // 重新加载消息
            messagesEl.innerHTML = '';
            var chatList = loadMessagesFromStorage();
            renderMergedMessages(chatList, []);
          }
        });
      }
    }
    // Header菜单按钮点击事件
    var menuBtn = document.getElementById('dazhi-panel-menu-btn');
    var menu = document.getElementById('dazhi-panel-menu');
    var switchRoomItem = document.getElementById('dazhi-menu-switch-room');
    var roomSelectMenu = document.getElementById('dazhi-room-select-menu');
    if (menuBtn && menu) {
      menuBtn.addEventListener('click', function(e) {
        e.stopPropagation();
        menu.style.display = menu.style.display === 'none' ? 'block' : 'none';
        // 显示切换群聊下拉框
        if (roomSelectMenu && switchRoomItem) {
          roomSelectMenu.style.display = 'block';
        }
      });
      // 点击外部关闭菜单
      document.addEventListener('click', function(e) {
        if (!menuBtn.contains(e.target) && !menu.contains(e.target)) {
          menu.style.display = 'none';
          if (roomSelectMenu) roomSelectMenu.style.display = 'none';
        }
      });
    }
  })();
